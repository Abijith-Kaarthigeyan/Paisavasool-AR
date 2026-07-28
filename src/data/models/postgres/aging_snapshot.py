from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class AgingSnapshot(Base):
    __tablename__ = "aging_snapshots"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.customers.id"), nullable=False
    )
    invoice_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.invoices.id"), nullable=False
    )
    outstanding_amount: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    aging_bucket: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    customer = relationship("Customer")
    invoice = relationship("Invoice")

    __table_args__ = (
        UniqueConstraint(
            "snapshot_date", "invoice_id", name="uq_snapshot_date_invoice"
        ),
    )
