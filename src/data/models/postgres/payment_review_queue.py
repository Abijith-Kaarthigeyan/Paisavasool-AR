from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class PaymentReviewQueue(Base):
    """SQLAlchemy model for the payment review queue.

    Attributes:
        id: Unique identifier.
        payment_id: Foreign key to the payment record.
        review_reason: Explanation of why review is needed.
        confidence: Confidence score of the match.
        status: Current review status (PENDING, APPROVED, REJECTED).
        assigned_to: User ID assigned to review this item.
    """

    __tablename__ = "payment_review_queue"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.payments.id"), nullable=False
    )
    review_reason: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="PENDING", nullable=False)
    assigned_to: Mapped[UUID | None] = mapped_column(nullable=True)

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
    payment = relationship("Payment", back_populates="reviews")

    @property
    def suggested_customer_id(self) -> UUID | None:
        return self.payment.customer_id if self.payment else None

    @property
    def suggested_customer_name(self) -> str | None:
        return (
            self.payment.customer.customer_name
            if self.payment and self.payment.customer
            else None
        )

    @property
    def suggested_customer_code(self) -> str | None:
        return (
            self.payment.customer.customer_code
            if self.payment and self.payment.customer
            else None
        )
