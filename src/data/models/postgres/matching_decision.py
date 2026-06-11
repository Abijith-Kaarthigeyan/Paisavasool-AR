from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class MatchingDecision(Base):
    """SQLAlchemy model for recording matching decisions.

    Attributes:
        id: Unique identifier.
        payment_id: Foreign key to the payment record.
        decision_type: Type of decision category (e.g. SINGLE_INVOICE, NO_INVOICE).
        confidence: Confidence score of the match.
        decision_reason: Details/justification of the decision.
        decision_status: Decision state (AUTO_APPROVED, MANUALLY_APPROVED, REJECTED).
        created_by: The user ID or agent ID that created the decision.
    """

    __tablename__ = "matching_decisions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.payments.id"), nullable=False
    )
    decision_type: Mapped[str] = mapped_column(String(50), nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    decision_reason: Mapped[str] = mapped_column(Text, nullable=False)
    decision_status: Mapped[str] = mapped_column(String(50), nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(nullable=True)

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
    payment = relationship("Payment", back_populates="decisions")
