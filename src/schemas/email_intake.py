from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class EmailAttachmentDTO(BaseModel):
    """Schema representing an email attachment payload sent to the Dispute Service."""

    filename: str = Field(..., description="The name of the file.")
    mime_type: str = Field(..., description="The MIME type of the file.")
    storage_path: str | None = Field(
        None, description="The S3 or local storage path of the file."
    )
    content_base64: str | None = Field(
        None, description="Base64-encoded file bytes for dispute case intake."
    )


class EmailIntakeDTO(BaseModel):
    """Schema representing the customer email communication sent to the Dispute Service."""

    customer_email: EmailStr = Field(..., description="The sender's email address.")
    email_subject: str | None = Field(None, description="The subject of the email.")
    email_body: str | None = Field(
        None, description="The plain text body of the email."
    )
    message_id: str | None = Field(None, description="Unique message ID of the email.")
    gmail_thread_id: str | None = Field(
        None, description="Gmail thread ID shared by all messages in the conversation."
    )
    rfc_message_id: str | None = Field(
        None, description="RFC Message-ID header of the inbound email."
    )
    in_reply_to: str | None = Field(
        None, description="In-Reply-To header from the inbound email."
    )
    references: str | None = Field(
        None, description="References header from the inbound email."
    )
    raw_content: str | None = Field(
        None, description="Normalized email and attachment text."
    )
    received_at: str | None = Field(
        None, description="RFC3339 formatted timestamp when the email was received."
    )
    attachments: list[EmailAttachmentDTO] = Field(
        default_factory=list, description="Associated email attachments."
    )


class EmailIntakeResponseSchema(BaseModel):
    """Schema representing the structured classification response from the LLM agent."""

    document_type: Literal["PAYMENT", "DISPUTE", "PROMISE", "OTHER"] = Field(
        ..., description="Classified document/email category."
    )
    confidence: float = Field(
        ..., description="Confidence score between 0.0 and 100.0."
    )
    reasoning: list[str] = Field(
        ..., description="List of reasoning bullet points explaining the decision."
    )
    invoice_number: str | None = Field(
        None,
        description="Invoice number extracted for PROMISE emails; null otherwise.",
    )
    promised_date: date | None = Field(
        None,
        description="Promised payment date (ISO) for PROMISE emails; null otherwise.",
    )
    promised_amount: float | None = Field(
        None,
        description="Optional promised amount for PROMISE emails; null to use outstanding.",
    )


class EmailIntakeManualActionRequest(BaseModel):
    """Request body for associate manual review actions on an email intake."""

    action: Literal["ROUTE_PAYMENT", "ROUTE_DISPUTE", "ROUTE_PROMISE", "DISMISS"]
    reason: str | None = Field(
        None, description="Optional notes for audit when dismissing."
    )
    invoice_number: str | None = Field(
        None, description="Override invoice number when routing as PROMISE."
    )
    promised_date: date | None = Field(
        None, description="Override promised date when routing as PROMISE."
    )
    promised_amount: float | None = Field(
        None,
        gt=0,
        description="Override promised amount when routing as PROMISE.",
    )


class EmailPollResponse(BaseModel):
    """Result of a manual Gmail inbox poll."""

    unread_found: int = Field(..., description="Unread messages found in Gmail.")
    processed: int = Field(..., description="Emails fully classified and routed.")
    skipped: int = Field(..., description="Emails skipped (already processed).")
    failed: int = Field(..., description="Emails that failed extraction or routing.")


class EmailIntakeDetailsResponse(BaseModel):
    """Schema for returning EmailIntake record details to client/frontend."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    message_id: str
    customer_email: EmailStr
    email_subject: str | None
    email_body: str | None
    raw_content: str | None
    classification: str | None
    confidence: float | None
    reasoning: list[str] | None
    routing_status: str
    dispute_case_id: UUID | None
    payment_upload_id: UUID | None
    payment_promise_id: UUID | None = None
    extraction: dict[str, Any] | None = None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
