import json
import os
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from src.config.settings import settings
from src.observability.logging.logger import logger

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
]


def get_gmail_service() -> Any:
    """Build and return the Gmail API client.

    Loads OAuth credentials from ``GMAIL_TOKEN_PATH`` or ``GMAIL_TOKEN_JSON``,
    refreshes expired tokens, and persists refreshed tokens back to the token file.
    """
    creds = None
    token_path = settings.GMAIL_TOKEN_PATH

    if token_path and os.path.exists(token_path):
        try:
            creds = Credentials.from_authorized_user_file(token_path, SCOPES)
        except Exception as e:
            logger.error(
                "Failed to load Gmail credentials token from path %s: %s",
                token_path,
                e,
            )

    if (not creds or not creds.valid) and settings.GMAIL_TOKEN_JSON:
        try:
            token_data = json.loads(settings.GMAIL_TOKEN_JSON)
            creds = Credentials.from_authorized_user_info(token_data, SCOPES)
        except Exception as e:
            logger.error("Failed to load credentials from GMAIL_TOKEN_JSON: %s", e)

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            if token_path:
                with open(token_path, "w") as token_file:
                    token_file.write(creds.to_json())
        except Exception as e:
            logger.error("Failed to refresh Gmail API credentials: %s", e)

    if not creds or not creds.valid:
        logger.error("Gmail credentials are missing, expired, or invalid.")
        raise ValueError("Gmail credentials not available.")

    return build("gmail", "v1", credentials=creds)
