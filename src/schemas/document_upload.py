from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

DocumentType = Literal["INVOICE", "PAYMENT", "PURCHASE_ORDER", "GRN", "UNKNOWN"]
DocumentFileStatus = Literal["PENDING_CONFIRMATION", "READY", "ROUTED", "FAILED"]
DocumentSessionStatus = Literal[
    "CLASSIFYING", "AWAITING_CONFIRMATION", "ROUTING", "COMPLETED", "FAILED"
]
DocumentTargetType = Literal["INVOICE_BATCH", "PO_BATCH", "PAYMENT_UPLOAD", "GRN_BATCH"]

CONFIDENCE_THRESHOLD = 80.0


class DocumentClassificationSchema(BaseModel):
    """Structured classification response from the document classification agent."""

    document_type: DocumentType = Field(
        ..., description="Classified document category."
    )
    confidence: float = Field(
        ..., description="Confidence score between 0.0 and 100.0."
    )
    reasoning: list[str] = Field(
        ..., description="Reasoning bullet points explaining the decision."
    )


class DocumentUploadFileConfirmation(BaseModel):
    """User override for an ambiguous file before routing."""

    file_id: UUID
    document_type: Literal["INVOICE", "PAYMENT", "PURCHASE_ORDER", "GRN"]


class DocumentUploadFileResponse(BaseModel):
    """Per-file state within a document upload session."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    file_name: str
    predicted_type: str | None
    confirmed_type: str | None
    confidence: float | None
    reasoning: list[str] | None
    status: str
    target_type: str | None
    target_id: UUID | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class DocumentUploadSessionResponse(BaseModel):
    """Full session summary returned after ingest, confirm, or status poll."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_file_name: str
    uploaded_by: UUID
    status: str
    files: list[DocumentUploadFileResponse]
    created_at: datetime
    updated_at: datetime


class DocumentUploadIngestResponse(BaseModel):
    """Response after uploading and classifying documents."""

    session_id: UUID
    status: DocumentSessionStatus
    files: list[DocumentUploadFileResponse]
    requires_confirmation: bool


class DocumentUploadConfirmRequest(BaseModel):
    """Request body for confirming ambiguous file classifications before routing."""

    confirmations: list[DocumentUploadFileConfirmation]
