"""Helpers for extracting RFC email headers from Gmail API payloads."""


def get_email_header(headers: list[dict], name: str) -> str | None:
    """Returns a header value from a Gmail message payload headers list."""
    target = name.lower()
    for header in headers:
        if header.get("name", "").lower() == target:
            value = header.get("value")
            if value:
                return str(value).strip()
    return None


def extract_thread_metadata(msg: dict) -> dict[str, str | None]:
    """Extracts thread-correlation metadata from a Gmail API message object."""
    headers = msg.get("payload", {}).get("headers", [])
    return {
        "gmail_thread_id": msg.get("threadId"),
        "rfc_message_id": get_email_header(headers, "Message-ID"),
        "in_reply_to": get_email_header(headers, "In-Reply-To"),
        "email_references": get_email_header(headers, "References"),
    }
