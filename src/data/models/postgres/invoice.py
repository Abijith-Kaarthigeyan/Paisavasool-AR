from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    invoice_number: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.customers.id"), nullable=False
    )
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="INR", nullable=False)
    subtotal_amount: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    tax_amount: Mapped[float] = mapped_column(
        Numeric(15, 2), default=0.0, nullable=False
    )
    total_amount: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    outstanding_amount: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="PENDING", nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.invoice_upload_batches.id"), nullable=False
    )
    po_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    po_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.purchase_orders.id"), nullable=True
    )

    # Soft Delete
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

    customer = relationship("Customer", back_populates="invoices")
    batch = relationship("InvoiceUploadBatch", back_populates="invoices")
    purchase_order = relationship("PurchaseOrder", back_populates="invoices")
    items = relationship(
        "InvoiceItem", back_populates="invoice", cascade="all, delete-orphan"
    )
    extractions = relationship("InvoiceExtractionResult", back_populates="invoice")
    reviews = relationship("ReviewQueue", back_populates="invoice")
    versions = relationship("InvoiceVersion", back_populates="invoice")
