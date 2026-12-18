from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Pagewatch"
    database_url: str
    secret_key: str

    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    test_database_url: str | None = None

    fetch_timeout_seconds: float = 15.0
    fetch_max_bytes: int = 2_000_000
    fetch_max_redirects: int = 5
    fetch_user_agent: str = "PagewatchBot/0.1"

    max_consecutive_failures: int = 5

    worker_poll_seconds: float = 30.0
    worker_lease_minutes: int = 5

    summary_provider: Literal["rules"] = "rules"
    summary_max_diff_chars: int = 8000

    notification_max_attempts: int = 5
    notification_lease_seconds: int = 120
    notification_retry_base_seconds: int = 30
    notification_retry_max_seconds: int = 3600

    telegram_bot_token: str | None = None
    telegram_api_base: str = "https://api.telegram.org"
    telegram_bot_username: str | None = None
    telegram_link_code_ttl_seconds: int = 600

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()
