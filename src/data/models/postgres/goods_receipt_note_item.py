from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class GoodsReceiptNoteItem(Base):
    __tablename__ = "goods_receipt_note_items"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    grn_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.goods_receipt_notes.id"), nullable=False, index=True
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False)

    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_by: Mapped[UUID | None] = mapped_column(nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    goods_receipt_note = relationship("GoodsReceiptNote", back_populates="items")
