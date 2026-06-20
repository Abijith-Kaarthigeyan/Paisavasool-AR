from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class CollectionActivity(Base):
    __tablename__ = "collection_activities"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    collection_case_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.collection_cases.id"), nullable=False
    )
    activity_type: Mapped[str] = mapped_column(String(100), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    performed_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("auth.users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    collection_case = relationship("CollectionCase", back_populates="activities")
    performer = relationship("UserMapping", foreign_keys=[performed_by])
