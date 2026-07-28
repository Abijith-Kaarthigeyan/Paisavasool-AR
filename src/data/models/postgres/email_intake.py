from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from src.data.clients.postgres_client import Base


class EmailIntake(Base):
    """SQLAlchemy model for storing and tracking email intakes, classification, and routing results.

    Attributes:
        id: Unique identifier for the email intake.
        message_id: The unique Gmail message identifier (used as idempotency key).
        customer_email: The sender's email address.
        email_subject: Subject line of the email.
        email_body: Body content of the email.
        raw_content: Normalized string content used for classification.
        classification: Classification result (PAYMENT, DISPUTE, PROMISE, OTHER).
        confidence: Classification confidence score (0.0 to 100.0).
        reasoning: JSON array detailing the reasoning behind the classification.
        routing_status: Current routing status (PENDING, AUTO_ROUTED, LOW_CONFIDENCE_ROUTED, MANUAL_REVIEW, MANUAL_ROUTED, DISMISSED, FAILED).
        dispute_case_id: Resolved dispute case ID if routed to Dispute Service.
        payment_upload_id: Resolved payment upload ID if routed to Payment upload workflow.
        payment_promise_id: Resolved payment promise ID if routed to promise creation.
        extraction: Structured extraction payload (e.g. PROMISE invoice/date/amount).
        error_message: Detailed error message if routing or classification failed.
        created_at: Audit timestamp for record creation.
        updated_at: Audit timestamp for record modification.
    """

    __tablename__ = "email_intakes"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    message_id: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    gmail_thread_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True, index=True
    )
    rfc_message_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    in_reply_to: Mapped[str | None] = mapped_column(String(512), nullable=True)
    email_references: Mapped[str | None] = mapped_column(Text, nullable=True)
    customer_email: Mapped[str] = mapped_column(String(255), nullable=False)
    email_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_content: Mapped[str | None] = mapped_column(Text, nullable=True)

    classification: Mapped[str | None] = mapped_column(String(50), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    reasoning: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    routing_status: Mapped[str] = mapped_column(
        String(50), default="PENDING", nullable=False
    )
    dispute_case_id: Mapped[UUID | None] = mapped_column(nullable=True)
    payment_upload_id: Mapped[UUID | None] = mapped_column(nullable=True)
    payment_promise_id: Mapped[UUID | None] = mapped_column(nullable=True)
    extraction: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
