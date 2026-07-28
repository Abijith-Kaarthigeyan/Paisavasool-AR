from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.aging_snapshot import AgingSnapshot


class AgingSnapshotRepository:
    """Repository class for DB access to AgingSnapshot."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_date_and_invoice(
        self, snapshot_date: date, invoice_id: UUID
    ) -> AgingSnapshot | None:
        """Fetch snapshot for a specific date and invoice."""
        result = await self.db.execute(
            select(AgingSnapshot).where(
                AgingSnapshot.snapshot_date == snapshot_date,
                AgingSnapshot.invoice_id == invoice_id,
            )
        )
        return result.scalar_one_or_none()

    async def create_or_update_snapshot(
        self,
        *,
        snapshot_date: date,
        customer_id: UUID,
        invoice_id: UUID,
        outstanding_amount: float,
        aging_bucket: str,
    ) -> AgingSnapshot:
        """Create or update an aging snapshot (idempotent)."""
        existing = await self.get_by_date_and_invoice(snapshot_date, invoice_id)
        if existing:
            existing.outstanding_amount = outstanding_amount
            existing.aging_bucket = aging_bucket
            await self.db.flush()
            return existing

        snapshot = AgingSnapshot(
            snapshot_date=snapshot_date,
            customer_id=customer_id,
            invoice_id=invoice_id,
            outstanding_amount=outstanding_amount,
            aging_bucket=aging_bucket,
        )
        self.db.add(snapshot)
        await self.db.flush()
        return snapshot
