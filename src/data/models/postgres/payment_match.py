from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class PaymentMatch(Base):
    """SQLAlchemy model for mapping payments to invoices.

    Attributes:
        id: Unique identifier.
        payment_id: Foreign key to the payment record.
        invoice_id: Foreign key to the invoice record.
        matched_amount: Amount allocated to this invoice.
        confidence_score: Score calculated by matching/confidence service.
        match_type: Classification of the match (e.g. EXACT, FUZZY, MANUAL).
    """

    __tablename__ = "payment_matches"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.payments.id"), nullable=False
    )
    invoice_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.invoices.id"), nullable=False
    )
    matched_amount: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    confidence_score: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    match_type: Mapped[str] = mapped_column(String(50), nullable=False)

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
    payment = relationship("Payment", back_populates="matches")
    invoice = relationship("Invoice")
