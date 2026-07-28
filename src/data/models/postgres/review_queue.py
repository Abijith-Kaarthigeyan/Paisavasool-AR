from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class ReviewQueue(Base):
    __tablename__ = "review_queue"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.invoice_upload_batches.id"), nullable=False
    )
    invoice_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.invoices.id"), nullable=True
    )
    batch_file_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.invoice_upload_files.id"), nullable=True
    )
    proposed_invoice_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    review_reason: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="PENDING", nullable=False)
    assigned_to: Mapped[UUID | None] = mapped_column(nullable=True)
    resolved_by: Mapped[UUID | None] = mapped_column(nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    invoice = relationship("Invoice", back_populates="reviews")
    batch_file = relationship("InvoiceUploadFile")
