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
    GROQ_API_KEY: str = ""
    GROQ_API_KEY_2: str = ""
    GROQ_MODEL_NAME: str = "llama-3.3-70b-versatile"
    OPENROUTER_API_KEY: str = ""

    # Gmail API Configurations
    GMAIL_CLIENT_ID: str = (
        "339784682977-2mohqo8g1ogm6g2g7tlcf4ff6nottpuu.apps.googleusercontent.com"
    )
    GMAIL_CLIENT_SECRET: str = ""
    GMAIL_TOKEN_JSON: str = ""
    GMAIL_TOKEN_PATH: str = "token.json"
    EMAIL_POLLING_INTERVAL_SECONDS: int = 30
    EMAIL_POLLING_ENABLED: bool = True
    EMAIL_SEND_ENABLED: bool = False
    GMAIL_SENDER_EMAIL: str = ""

    # Uploaded purchase-order / GRN PDF storage
    STORAGE_BACKEND: str = "local"
    GCS_BUCKET: str = ""
    GCS_PO_PREFIX: str = "paisavasool/uploaded-po"
    PO_DOCUMENT_STORAGE_DIR: str = "/data/uploaded-po"
    GCS_GRN_PREFIX: str = "paisavasool/uploaded-grn"
    GRN_DOCUMENT_STORAGE_DIR: str = "/data/uploaded-grn"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
