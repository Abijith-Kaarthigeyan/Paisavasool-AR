from fastapi import APIRouter, Depends

from src.core.services.gmail_send_service import (
    EmailAttachmentPayload,
    GmailSendService,
)
from src.schemas.email_send import EmailSendRequest, EmailSendResponse

router = APIRouter(prefix="/emails", tags=["Email Send"])


def get_gmail_send_service() -> GmailSendService:
    return GmailSendService()


@router.post("/send", response_model=EmailSendResponse)
async def send_email(
    payload: EmailSendRequest,
    send_service: GmailSendService = Depends(get_gmail_send_service),
) -> EmailSendResponse:
    """Send an outbound email via Gmail.

    Authenticated callers (service JWT or user token) may invoke this endpoint.
    Actual delivery is gated by ``EMAIL_SEND_ENABLED``.
    """
    attachments = [
        EmailAttachmentPayload(
            filename=item.filename,
            content_base64=item.content_base64,
            mime_type=item.mime_type,
        )
        for item in payload.attachments
    ]
    result = await send_service.send_email(
        to=payload.to,
        subject=payload.subject,
        body=payload.body,
        thread_id=payload.thread_id,
        in_reply_to=payload.in_reply_to,
        references=payload.references,
        attachments=attachments or None,
    )
    return EmailSendResponse(
        gmail_message_id=result.gmail_message_id,
        gmail_thread_id=result.gmail_thread_id,
        rfc_message_id=result.rfc_message_id,
        sent=result.sent,
    )
