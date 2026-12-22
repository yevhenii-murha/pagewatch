from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app import __version__


class Settings(BaseSettings):
    app_name: str = "Pagewatch"
    database_url: str
    secret_key: str

    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    test_database_url: str | None = None

    # Read by compose.yaml, not by the app. Declared because Docker Compose uses the
    # same .env, and an undeclared key there fails at startup
    postgres_password: str | None = None
    api_port: int = 8000

    fetch_timeout_seconds: float = 15.0
    fetch_max_bytes: int = 2_000_000
    fetch_max_redirects: int = 5
    # Characters of extracted text, before whitespace is normalized. Nested matches
    # repeat their text, so a small page can yield far more than fetch_max_bytes
    extract_max_chars: int = Field(default=500_000, gt=0)
    # Says honestly who is asking and where to read about it. Printable ASCII only,
    # with no blanks around it: anything else would break every request, so it
    # fails at startup instead
    fetch_user_agent: str = Field(
        default=(
            f"Pagewatch/{__version__} (+https://github.com/yevhenii-murha/pagewatch)"
        ),
        pattern=r"^[!-~]([ -~]*[!-~])?$",
    )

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

    cookie_secure: bool = False  # True when the site is served over HTTPS

    rate_limit_enabled: bool = True
    rate_limit_register_attempts: int = 5  # per IP
    rate_limit_register_window_seconds: float = 3600
    rate_limit_login_attempts: int = 10  # per IP
    rate_limit_login_window_seconds: float = 300
    rate_limit_link_code_attempts: int = 5  # per user
    rate_limit_link_code_window_seconds: float = 600
    rate_limit_monitor_create_attempts: int = 20  # per user
    rate_limit_monitor_create_window_seconds: float = 3600
    rate_limit_selector_check_attempts: int = 10  # per user
    rate_limit_selector_check_window_seconds: float = 600

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["text", "json"] = "text"

    model_config = SettingsConfigDict(env_file=".env")

    @field_validator("log_level", "log_format", mode="before")
    @classmethod
    def _normalize_case(cls, value: object, info) -> object:
        # LOG_LEVEL=info and LOG_FORMAT=JSON are accepted; LOG_LEVEL=verbose fails
        if not isinstance(value, str):
            return value
        value = value.strip()
        return value.upper() if info.field_name == "log_level" else value.lower()


settings = Settings()
