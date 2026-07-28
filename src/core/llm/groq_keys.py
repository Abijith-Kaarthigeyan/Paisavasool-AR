"""Shared Groq API key fallback helpers for AR-service LLM agents."""

from src.config.settings import settings


def groq_key_usable(key: str | None) -> bool:
    return bool(key and not key.startswith("mock-") and key.strip() != "")


def iter_groq_api_keys() -> list[tuple[str, str]]:
    """Return configured Groq API keys in fallback order as (label, key)."""
    keys: list[tuple[str, str]] = []
    if groq_key_usable(settings.GROQ_API_KEY):
        keys.append(("Groq API", settings.GROQ_API_KEY.strip()))
    if groq_key_usable(settings.GROQ_API_KEY_2):
        keys.append(("Groq API 2", settings.GROQ_API_KEY_2.strip()))
    return keys
