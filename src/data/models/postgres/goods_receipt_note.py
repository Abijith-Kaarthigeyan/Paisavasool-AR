from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class GoodsReceiptNote(Base):
    __tablename__ = "goods_receipt_notes"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    grn_number: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    grn_date: Mapped[date] = mapped_column(Date, nullable=False)
    po_number: Mapped[str | None] = mapped_column(
        String(100), nullable=True, index=True
    )
    po_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.purchase_orders.id"), nullable=True, index=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="UNLINKED", nullable=False)
    batch_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.grn_upload_batches.id"), nullable=True
    )
    source_file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_by: Mapped[UUID | None] = mapped_column(nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    purchase_order = relationship("PurchaseOrder", back_populates="goods_receipt_notes")
    batch = relationship("GrnUploadBatch", back_populates="goods_receipt_notes")
    items = relationship(
        "GoodsReceiptNoteItem",
        back_populates="goods_receipt_note",
        cascade="all, delete-orphan",
    )
