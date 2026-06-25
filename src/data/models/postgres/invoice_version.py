from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class InvoiceVersion(Base):
    __tablename__ = "invoice_versions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    invoice_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.invoices.id"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    invoice_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    items_snapshot: Mapped[list] = mapped_column(JSONB, nullable=False)
    change_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    change_source: Mapped[str] = mapped_column(String(50), nullable=False)
    dispute_id: Mapped[UUID | None] = mapped_column(nullable=True)
    recommendation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    invoice = relationship("Invoice", back_populates="versions")

    __table_args__ = (
        UniqueConstraint(
            "invoice_id", "version_number", name="uq_invoice_version_number"
        ),
    )
