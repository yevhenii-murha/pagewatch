import pytest
from pydantic import ValidationError

from app import __version__
from app.core.config import Settings


def test_unknown_summary_provider_is_rejected():
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+asyncpg://x",
            secret_key="x",
            summary_provider="nope",
        )


def test_default_summary_provider_is_rules():
    settings = Settings(database_url="postgresql+asyncpg://x", secret_key="x")
    assert settings.summary_provider == "rules"


def make_settings(**values):
    # Independent of the developer's .env
    return Settings(
        _env_file=None, database_url="postgresql+asyncpg://x", secret_key="x", **values
    )


@pytest.mark.parametrize("value", [0, -1])
def test_text_limit_must_be_positive(value):
    with pytest.raises(ValidationError):
        make_settings(extract_max_chars=value)


def test_default_user_agent_names_pagewatch(monkeypatch):
    monkeypatch.delenv("FETCH_USER_AGENT", raising=False)
    assert make_settings().fetch_user_agent == (
        f"Pagewatch/{__version__} (+https://github.com/yevhenii-murha/pagewatch)"
    )


def test_user_agent_can_be_overridden(monkeypatch):
    monkeypatch.setenv("FETCH_USER_AGENT", "MyWatch/2.0 (+https://example.com)")
    assert make_settings().fetch_user_agent == "MyWatch/2.0 (+https://example.com)"


@pytest.mark.parametrize("value", ["", "   ", "Bot/1\r\nX-Evil: 1", "Bot/1\n", "Бот/1"])
def test_unusable_user_agent_fails_at_startup(value):
    with pytest.raises(ValidationError):
        make_settings(fetch_user_agent=value)
