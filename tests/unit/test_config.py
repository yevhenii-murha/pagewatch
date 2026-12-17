import pytest
from pydantic import ValidationError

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
