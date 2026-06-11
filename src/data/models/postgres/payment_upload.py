from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from src.data.clients.postgres_client import Base


class PaymentUpload(Base):
    """SQLAlchemy model for storing uploaded payment documents before extraction.

    Attributes:
        id: Unique identifier for the payment upload.
        file_name: The name of the uploaded PDF file.
        raw_text: The plain text extracted from the PDF.
        status: The current processing status (e.g. UPLOADED, PROCESSING, MATCHED, FAILED).
        uploaded_by: The user ID who uploaded the payment.
        uploaded_at: The timestamp when the PDF was received.
        processing_started_at: The timestamp when the matching workflow started.
        processing_completed_at: The timestamp when the matching workflow completed.
        error_message: Any error message if the workflow or extraction failed.
        is_deleted: Soft delete indicator.
        deleted_at: Timestamp of soft deletion.
        deleted_by: User ID who soft-deleted the record.
        created_at: Audit timestamp for record creation.
        updated_at: Audit timestamp for record modification.
    """

    __tablename__ = "payment_uploads"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="UPLOADED", nullable=False)
    uploaded_by: Mapped[UUID] = mapped_column(nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processing_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Soft Delete / Data Retention
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_by: Mapped[UUID | None] = mapped_column(nullable=True)

    # System Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
