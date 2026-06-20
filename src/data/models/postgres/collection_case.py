from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class CollectionCase(Base):
    __tablename__ = "collection_cases"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    invoice_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.invoices.id"), nullable=False
    )
    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.customers.id"), nullable=False
    )
    outstanding_amount_snapshot: Mapped[float] = mapped_column(
        Numeric(15, 2), nullable=False
    )
    aging_bucket: Mapped[str] = mapped_column(String(50), nullable=False)
    priority: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="OPEN", nullable=False)

    assigned_to: Mapped[UUID | None] = mapped_column(
        ForeignKey("auth.users.id"), nullable=True
    )
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    manager_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("auth.users.id"), nullable=True
    )
    escalated_to_manager_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("auth.users.id"), nullable=True
    )
    escalated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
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

    # Relationships
    invoice = relationship("Invoice", foreign_keys=[invoice_id])
    customer = relationship("Customer", foreign_keys=[customer_id])
    assigned_associate = relationship("UserMapping", foreign_keys=[assigned_to])
    manager_associate = relationship("UserMapping", foreign_keys=[manager_id])
    escalated_manager = relationship(
        "UserMapping", foreign_keys=[escalated_to_manager_id]
    )

    activities = relationship(
        "CollectionActivity",
        back_populates="collection_case",
        cascade="all, delete-orphan",
    )
    promises = relationship(
        "PaymentPromise",
        back_populates="collection_case",
        cascade="all, delete-orphan",
    )
    reminders = relationship(
        "ReminderHistory",
        back_populates="collection_case",
        cascade="all, delete-orphan",
    )


# Partial UNIQUE constraint to allow only one active collection case per invoice
Index(
    "uq_active_collection_case_invoice",
    CollectionCase.invoice_id,
    unique=True,
    postgresql_where=(CollectionCase.status != "CLOSED"),
)
