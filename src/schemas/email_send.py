from pydantic import BaseModel, EmailStr, Field


class EmailSendAttachment(BaseModel):
    filename: str = Field(min_length=1)
    content_base64: str = Field(min_length=1)
    mime_type: str = Field(default="application/pdf")


class EmailSendRequest(BaseModel):
    to: EmailStr
    subject: str = Field(min_length=1)
    body: str = Field(min_length=1)
    thread_id: str | None = None
    in_reply_to: str | None = None
    references: str | None = None
    attachments: list[EmailSendAttachment] = Field(default_factory=list)


class EmailSendResponse(BaseModel):
    gmail_message_id: str | None = None
    gmail_thread_id: str | None = None
    rfc_message_id: str | None = None
    sent: bool
