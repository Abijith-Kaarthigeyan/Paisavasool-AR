from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "Paisa Vasool AR Service"
    ENVIRONMENT: str = "local"

    DB_ASYNC_URL: str
    DB_SYNC_URL: str
    REDIS_URL: str = "redis://redis:6379/0"

    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    AUTH_SERVICE_URL: str = "http://auth-service:8000"
    DISPUTE_SERVICE_URL: str = "http://localhost:8002"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL_NAME: str = "gpt-4o-mini"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL_NAME: str = "gemini-2.5-flash"
    OPENROUTER_API_KEY: str = ""

    # Gmail API Configurations
    GMAIL_CLIENT_ID: str = (
        "339784682977-2mohqo8g1ogm6g2g7tlcf4ff6nottpuu.apps.googleusercontent.com"
    )
    GMAIL_CLIENT_SECRET: str = ""
    GMAIL_TOKEN_JSON: str = ""
    GMAIL_TOKEN_PATH: str = "token.json"
    EMAIL_POLLING_INTERVAL_SECONDS: int = 300
    EMAIL_POLLING_ENABLED: bool = False
    EMAIL_SEND_ENABLED: bool = False
    GMAIL_SENDER_EMAIL: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
