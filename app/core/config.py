from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Pagewatch"
    database_url: str
    secret_key: str

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()
