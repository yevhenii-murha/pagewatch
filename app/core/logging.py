import json
import logging
import re
import sys
from datetime import UTC, datetime

from app.core.config import settings

TEXT_FORMAT = "%(asctime)s %(levelname)s [{service}] %(name)s: %(message)s"

# The same pattern as the filter in TelegramNotifier: a Bot API URL holds the token
_TOKEN_IN_URL = re.compile(r"/bot[^/\s]+/")

# Each of these logs every request at INFO, and the bot sends one every 30 s
_QUIET_LOGGERS = ("httpx", "httpcore")


def redact(text: str) -> str:
    """Hide the bot token in a finished log line, traceback included."""
    text = _TOKEN_IN_URL.sub("/bot***/", text)
    token = settings.telegram_bot_token
    if token:
        # A plain substring: the token may appear anywhere, not only in URLs
        text = text.replace(token, "***")
    return text


class RedactingTextFormatter(logging.Formatter):
    # A logging.Filter sees the record before the traceback is formatted, so the
    # redaction has to run on the formatter's output instead
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


class JsonFormatter(logging.Formatter):
    """One JSON object per line, with no dependencies beyond the standard library."""

    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        if record.exc_info:
            entry["exception"] = redact(self.formatException(record.exc_info))
        if record.stack_info:
            entry["stack"] = redact(self.formatStack(record.stack_info))
        return json.dumps(entry, ensure_ascii=False)


def setup_logging(service: str) -> None:
    """Configure the root logger for one process: api, worker or bot.

    Safe to call again: the root handlers are replaced, not added to.
    """
    handler = logging.StreamHandler(sys.stderr)
    if settings.log_format == "json":
        handler.setFormatter(JsonFormatter(service))
    else:
        handler.setFormatter(
            RedactingTextFormatter(TEXT_FORMAT.format(service=service))
        )

    root = logging.getLogger()
    for old in root.handlers[:]:
        root.removeHandler(old)
    root.addHandler(handler)
    root.setLevel(settings.log_level)

    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
