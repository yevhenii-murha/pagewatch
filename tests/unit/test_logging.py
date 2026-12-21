import io
import json
import logging
from datetime import datetime

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.core.logging import JsonFormatter, RedactingTextFormatter, setup_logging

TOKEN = "123456:FAKE-test-token"
URL = f"https://api.telegram.org/bot{TOKEN}/getUpdates"


@pytest.fixture(autouse=True)
def restore_logging(monkeypatch):
    """setup_logging changes global state; put everything back after each test."""
    monkeypatch.setattr(settings, "telegram_bot_token", TOKEN)
    monkeypatch.setattr(settings, "log_level", "INFO")
    monkeypatch.setattr(settings, "log_format", "text")
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    quiet = {name: logging.getLogger(name).level for name in ("httpx", "httpcore")}
    yield
    root.handlers[:] = saved_handlers
    root.setLevel(saved_level)
    for name, level in quiet.items():
        logging.getLogger(name).setLevel(level)


def capture(service="worker") -> io.StringIO:
    """Run setup_logging and point its handler at a buffer."""
    setup_logging(service)
    [handler] = logging.getLogger().handlers
    stream = io.StringIO()
    handler.setStream(stream)
    return stream


def fail_with(message):
    try:
        raise RuntimeError(message)
    except RuntimeError:
        logging.getLogger("pagewatch.test").exception("check failed")


def test_text_format():
    stream = capture("worker")
    logging.getLogger("pagewatch.test").warning("monitor %s failed", 7)
    line = stream.getvalue().strip()
    assert line.endswith("WARNING [worker] pagewatch.test: monitor 7 failed")
    datetime.strptime(line[:19], "%Y-%m-%d %H:%M:%S")


def test_json_format(monkeypatch):
    monkeypatch.setattr(settings, "log_format", "json")
    stream = capture("bot")
    logging.getLogger("pagewatch.test").info("bot started")
    fail_with("boom")

    first, second = (json.loads(line) for line in stream.getvalue().splitlines())
    assert set(first) == {"ts", "level", "service", "logger", "message"}
    assert (first["level"], first["service"], first["logger"], first["message"]) == (
        "INFO",
        "bot",
        "pagewatch.test",
        "bot started",
    )
    assert datetime.fromisoformat(first["ts"]).utcoffset().total_seconds() == 0
    assert "Traceback" in second["exception"]
    assert "RuntimeError: boom" in second["exception"]


def test_json_is_one_line_per_record(monkeypatch):
    monkeypatch.setattr(settings, "log_format", "json")
    stream = capture()
    logging.getLogger("pagewatch.test").info("line one\nline two «юнікод»")
    [line] = stream.getvalue().splitlines()
    assert json.loads(line)["message"] == "line one\nline two «юнікод»"


@pytest.mark.parametrize("log_format", ["text", "json"])
@pytest.mark.parametrize(
    "emit",
    [
        lambda log: log.info(f"calling {URL}"),  # in the message
        lambda log: log.info("calling %s", URL),  # in the args
        lambda log: log.info("token is %s", TOKEN),  # a bare substring
        lambda log: log.info("path /bot123:ABC/sendMessage"),  # another token in a URL
        lambda log: fail_with(f"cannot reach {URL}"),  # inside the traceback
        lambda log: fail_with(f"bad token {TOKEN}"),
    ],
)
def test_token_is_redacted(monkeypatch, log_format, emit):
    monkeypatch.setattr(settings, "log_format", log_format)
    stream = capture()
    emit(logging.getLogger("pagewatch.test"))
    output = stream.getvalue()
    assert output
    assert TOKEN not in output
    assert "FAKE" not in output
    assert "123:ABC" not in output


def test_redaction_keeps_the_rest_readable():
    stream = capture()
    logging.getLogger("pagewatch.test").info("calling %s now", URL)
    assert "calling https://api.telegram.org/bot***/getUpdates now" in stream.getvalue()


@pytest.mark.parametrize("token", ["", None])
def test_no_token_configured(monkeypatch, token):
    monkeypatch.setattr(settings, "telegram_bot_token", token)
    stream = capture()
    logging.getLogger("pagewatch.test").info("nothing to hide")
    assert "nothing to hide" in stream.getvalue()


def test_formatters_redact_on_their_own():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, TOKEN, None, None)
    assert TOKEN not in RedactingTextFormatter("%(message)s").format(record)
    assert TOKEN not in JsonFormatter("api").format(record)


def test_second_call_replaces_the_handler():
    setup_logging("api")
    setup_logging("api")
    assert len(logging.getLogger().handlers) == 1


def test_level_comes_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "log_level", "WARNING")
    stream = capture()
    log = logging.getLogger("pagewatch.test")
    log.info("hidden")
    log.warning("shown")
    assert logging.getLogger().level == logging.WARNING
    assert "hidden" not in stream.getvalue()
    assert "shown" in stream.getvalue()


def test_http_clients_are_quiet():
    setup_logging("bot")
    for name in ("httpx", "httpcore"):
        assert logging.getLogger(name).level == logging.WARNING


def make_settings(**values):
    return Settings(database_url="postgresql+asyncpg://x", secret_key="x", **values)


@pytest.mark.parametrize(
    "values", [{"log_format": "xml"}, {"log_level": "verbose"}, {"log_level": ""}]
)
def test_unknown_values_fail_at_startup(values):
    with pytest.raises(ValidationError):
        make_settings(**values)


def test_values_are_case_insensitive():
    s = make_settings(log_level=" debug ", log_format="JSON")
    assert (s.log_level, s.log_format) == ("DEBUG", "json")


def test_defaults():
    defaults = Settings.model_fields
    assert (defaults["log_level"].default, defaults["log_format"].default) == (
        "INFO",
        "text",
    )
