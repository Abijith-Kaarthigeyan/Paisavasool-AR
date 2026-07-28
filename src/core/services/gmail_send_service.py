import base64
from dataclasses import dataclass
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

from src.config.settings import settings
from src.core.exceptions.base import AppException
from src.core.services.gmail_client import get_gmail_service
from src.observability.logging.logger import logger


class GmailSendException(AppException):
    """Raised when the Gmail API fails to send an outbound message."""

    def __init__(self, message: str):
        super().__init__(message, status_code=502)


@dataclass(frozen=True)
class EmailAttachmentPayload:
    filename: str
    content_base64: str
    mime_type: str = "application/pdf"


@dataclass(frozen=True)
class SendResult:
    gmail_message_id: str | None
    gmail_thread_id: str | None
    rfc_message_id: str | None
    sent: bool


class GmailSendService:
    """Sends outbound email via the Gmail API using shared OAuth credentials."""

    def __init__(self) -> None:
        self._sender_email: str | None = None

    async def send_email(
        self,
        to: str,
        subject: str,
        body: str,
        *,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
        references: str | None = None,
        attachments: list[EmailAttachmentPayload] | None = None,
    ) -> SendResult:
        """Build a MIME message and send it through Gmail.

        When ``EMAIL_SEND_ENABLED`` is false, logs and returns a no-op result without
        calling the Gmail API (mirrors ``EMAIL_POLLING_ENABLED`` rollout behavior).
        """
        if not settings.EMAIL_SEND_ENABLED:
            logger.info(
                "EMAIL_SEND_ENABLED is false; skipping outbound send to=%s subject=%r",
                to,
                subject,
            )
            return SendResult(
                gmail_message_id=None,
                gmail_thread_id=None,
                rfc_message_id=None,
                sent=False,
            )

        try:
            service = get_gmail_service()
            sender_email = self._resolve_sender_email(service)
            raw_message = self._build_mime(
                to=to,
                subject=subject,
                body=body,
                sender_email=sender_email,
                in_reply_to=in_reply_to,
                references=references,
                attachments=attachments,
            )
            send_body: dict[str, str] = {"raw": raw_message}
            if thread_id:
                send_body["threadId"] = thread_id

            sent = (
                service.users().messages().send(userId="me", body=send_body).execute()
            )
            gmail_message_id = sent["id"]
            gmail_thread_id = sent.get("threadId")
            rfc_message_id = self._fetch_rfc_message_id(service, gmail_message_id)

            logger.info(
                "Sent Gmail message id=%s thread=%s to=%s",
                gmail_message_id,
                gmail_thread_id,
                to,
            )
            return SendResult(
                gmail_message_id=gmail_message_id,
                gmail_thread_id=gmail_thread_id,
                rfc_message_id=rfc_message_id,
                sent=True,
            )
        except ValueError as exc:
            raise GmailSendException(str(exc)) from exc
        except Exception as exc:
            logger.error("Gmail send failed for to=%s: %s", to, exc)
            raise GmailSendException(f"Gmail send failed: {exc}") from exc

    def _resolve_sender_email(self, service: Any) -> str:
        if settings.GMAIL_SENDER_EMAIL:
            return settings.GMAIL_SENDER_EMAIL

        if self._sender_email is None:
            profile = service.users().getProfile(userId="me").execute()
            self._sender_email = profile["emailAddress"]

        return self._sender_email

    def _build_mime(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        sender_email: str,
        in_reply_to: str | None,
        references: str | None,
        attachments: list[EmailAttachmentPayload] | None = None,
    ) -> str:
        if attachments:
            message: MIMEMultipart | MIMEText = MIMEMultipart()
            message.attach(MIMEText(body, "plain", "utf-8"))
            for attachment in attachments:
                file_bytes = base64.b64decode(attachment.content_base64)
                subtype = (
                    attachment.mime_type.split("/", 1)[1]
                    if "/" in attachment.mime_type
                    else "pdf"
                )
                part = MIMEApplication(file_bytes, _subtype=subtype)
                part.add_header(
                    "Content-Disposition",
                    "attachment",
                    filename=attachment.filename,
                )
                message.attach(part)
        else:
            message = MIMEText(body, "plain", "utf-8")

        message["To"] = to
        message["Subject"] = subject
        message["From"] = sender_email

        if in_reply_to:
            message["In-Reply-To"] = _format_message_id(in_reply_to)
        if references:
            message["References"] = references

        return base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")

    def _fetch_rfc_message_id(self, service: Any, gmail_message_id: str) -> str | None:
        msg = (
            service.users()
            .messages()
            .get(
                userId="me",
                id=gmail_message_id,
                format="metadata",
                metadataHeaders=["Message-ID"],
            )
            .execute()
        )
        headers = msg.get("payload", {}).get("headers", [])
        return next(
            (
                header["value"]
                for header in headers
                if header["name"].lower() == "message-id"
            ),
            None,
        )


def _format_message_id(message_id: str) -> str:
    normalized = message_id.strip()
    if normalized.startswith("<") and normalized.endswith(">"):
        return normalized
    return f"<{normalized.strip('<>')}>"
