from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class Payment(Base):
    """SQLAlchemy model for payment tracking.

    Attributes:
        id: Unique identifier.
        payment_upload_id: Foreign key to payment upload batch/record.
        customer_id: Foreign key to resolved customer (optional).
        customer_name_original: Original customer name extracted from PDF.
        payment_reference: Unique transaction reference.
        payment_amount: Total amount paid.
        payment_date: Date payment was made.
        currency: Currency used, default is INR.
        status: Current matching/settlement status.
    """

    __tablename__ = "payments"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    payment_upload_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.payment_uploads.id"), nullable=False
    )
    customer_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.customers.id"), nullable=True
    )
    customer_name_original: Mapped[str] = mapped_column(Text, nullable=False)
    payment_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payment_amount: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="INR", nullable=False)
    status: Mapped[str] = mapped_column(
        String(50), default="PROCESSING", nullable=False
    )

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

    # Relationships
    payment_upload = relationship("PaymentUpload")
    customer = relationship("Customer")
    matches = relationship(
        "PaymentMatch", back_populates="payment", cascade="all, delete-orphan"
    )
    credits = relationship(
        "CustomerCredit", back_populates="payment", cascade="all, delete-orphan"
    )
    decisions = relationship(
        "MatchingDecision", back_populates="payment", cascade="all, delete-orphan"
    )
    reviews = relationship(
        "PaymentReviewQueue", back_populates="payment", cascade="all, delete-orphan"
    )
