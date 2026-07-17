from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    po_number: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.customers.id"), nullable=False, index=True
    )
    po_date: Mapped[date] = mapped_column(Date, nullable=False)
    requested_delivery_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="INR", nullable=False)
    subtotal_amount: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    tax_amount: Mapped[float] = mapped_column(
        Numeric(15, 2), default=0.0, nullable=False
    )
    total_amount: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="OPEN", nullable=False)
    batch_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.purchase_order_upload_batches.id"), nullable=True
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

    customer = relationship("Customer", back_populates="purchase_orders")
    batch = relationship("PurchaseOrderUploadBatch", back_populates="purchase_orders")
    items = relationship(
        "PurchaseOrderItem",
        back_populates="purchase_order",
        cascade="all, delete-orphan",
    )
    invoices = relationship("Invoice", back_populates="purchase_order")
    goods_receipt_notes = relationship(
        "GoodsReceiptNote", back_populates="purchase_order"
    )
