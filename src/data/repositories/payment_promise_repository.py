from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.payment_promise import PaymentPromise


class PaymentPromiseRepository:
    """Repository class for DB access to PaymentPromise."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, promise_id: UUID) -> PaymentPromise | None:
        """Fetch a promise by its ID."""
        result = await self.db.execute(
            select(PaymentPromise).where(
                PaymentPromise.id == promise_id, PaymentPromise.is_deleted.is_(False)
            )
        )
        return result.scalar_one_or_none()

    async def get_active_by_case_id(
        self, collection_case_id: UUID
    ) -> PaymentPromise | None:
        """Fetch the active promise for a collection case."""
        result = await self.db.execute(
            select(PaymentPromise).where(
                PaymentPromise.collection_case_id == collection_case_id,
                PaymentPromise.status == "ACTIVE",
                PaymentPromise.is_deleted.is_(False),
            )
        )
        return result.scalars().first()

    async def create_promise(
        self,
        *,
        collection_case_id: UUID,
        promised_amount: float,
        promised_date: date,
        status: str = "ACTIVE",
    ) -> PaymentPromise:
        """Create a new payment promise."""
        promise = PaymentPromise(
            collection_case_id=collection_case_id,
            promised_amount=promised_amount,
            promised_date=promised_date,
            status=status,
        )
        self.db.add(promise)
        await self.db.flush()
        return promise

    async def update_promise(self, promise: PaymentPromise) -> PaymentPromise:
        """Update existing payment promise."""
        await self.db.flush()
        return promise

    async def list_by_case(
        self, collection_case_id: UUID, limit: int = 100, offset: int = 0
    ) -> list[PaymentPromise]:
        """List promises for a collection case."""
        result = await self.db.execute(
            select(PaymentPromise)
            .where(
                PaymentPromise.collection_case_id == collection_case_id,
                PaymentPromise.is_deleted.is_(False),
            )
            .order_by(PaymentPromise.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def list_active(
        self, limit: int = 100, offset: int = 0
    ) -> list[PaymentPromise]:
        """List all active promises."""
        result = await self.db.execute(
            select(PaymentPromise)
            .where(
                PaymentPromise.status == "ACTIVE", PaymentPromise.is_deleted.is_(False)
            )
            .order_by(PaymentPromise.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def list_all(self, limit: int = 100, offset: int = 0) -> list[PaymentPromise]:
        """List all promises (including fulfilled/broken)."""
        result = await self.db.execute(
            select(PaymentPromise)
            .where(PaymentPromise.is_deleted.is_(False))
            .order_by(PaymentPromise.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())
