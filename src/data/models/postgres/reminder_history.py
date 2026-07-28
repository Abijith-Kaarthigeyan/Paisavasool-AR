from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class ReminderHistory(Base):
    __tablename__ = "reminder_history"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    collection_case_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.collection_cases.id"), nullable=False
    )
    template_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.reminder_templates.id"), nullable=False
    )
    reminder_number: Mapped[int] = mapped_column(Integer, nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="PENDING", nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    sent_to: Mapped[str] = mapped_column(String(255), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    gmail_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    gmail_thread_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    rfc_message_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    collection_case = relationship("CollectionCase", back_populates="reminders")
    template = relationship("ReminderTemplate")
