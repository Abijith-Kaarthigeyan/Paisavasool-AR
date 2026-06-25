from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.invoice_version import InvoiceVersion


class InvoiceVersionRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_version(
        self,
        *,
        invoice_id: UUID,
        version_number: int,
        invoice_snapshot: dict,
        items_snapshot: list,
        change_reason: str | None,
        change_source: str,
        dispute_id: UUID | None,
        recommendation_id: UUID | None,
        created_by: str,
    ) -> InvoiceVersion:
        version = InvoiceVersion(
            invoice_id=invoice_id,
            version_number=version_number,
            invoice_snapshot=invoice_snapshot,
            items_snapshot=items_snapshot,
            change_reason=change_reason,
            change_source=change_source,
            dispute_id=dispute_id,
            recommendation_id=recommendation_id,
            created_by=created_by,
        )
        self.db.add(version)
        await self.db.flush()
        return version

    async def list_by_invoice_id(self, invoice_id: UUID) -> list[InvoiceVersion]:
        result = await self.db.execute(
            select(InvoiceVersion)
            .where(InvoiceVersion.invoice_id == invoice_id)
            .order_by(InvoiceVersion.version_number.asc())
        )
        return list(result.scalars().all())

    async def get_by_invoice_and_version(
        self, invoice_id: UUID, version_number: int
    ) -> InvoiceVersion | None:
        result = await self.db.execute(
            select(InvoiceVersion).where(
                InvoiceVersion.invoice_id == invoice_id,
                InvoiceVersion.version_number == version_number,
            )
        )
        return result.scalar_one_or_none()
