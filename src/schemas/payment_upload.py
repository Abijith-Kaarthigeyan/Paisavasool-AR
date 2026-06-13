from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class PaymentUploadCreateResponse(BaseModel):
    """Pydantic schema for the response after a successful payment upload."""

    upload_id: UUID
    status: str
    message: str

    class Config:
        from_attributes = True


class PaymentUploadResponse(BaseModel):
    """Pydantic schema representing the complete PaymentUpload entity metadata."""

    id: UUID
    file_name: str
    status: str
    uploaded_by: UUID
    uploaded_at: datetime
    processing_started_at: datetime | None = None
    processing_completed_at: datetime | None = None
    error_message: str | None = None
    raw_text: str | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class PaymentUploadStatusResponse(BaseModel):
    """Pydantic schema representing only the status of a specific payment upload."""

    upload_id: UUID
    status: str
    error_message: str | None = None

    class Config:
        from_attributes = True
