from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class CustomerCredit(Base):
    """SQLAlchemy model for customer credit records.

    Attributes:
        id: Unique identifier.
        customer_id: Foreign key to the customer record.
        payment_id: Foreign key to the payment record that created the credit.
        credit_amount: The amount of customer credit generated.
        status: The status of the credit (e.g. AVAILABLE, USED).
    """

    __tablename__ = "customer_credits"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.customers.id"), nullable=False
    )
    payment_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.payments.id"), nullable=False
    )
    credit_amount: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="AVAILABLE", nullable=False)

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
    customer = relationship("Customer")
    payment = relationship("Payment", back_populates="credits")
