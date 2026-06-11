from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.review_queue import ReviewQueue


class ReviewRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, review_id: UUID) -> ReviewQueue | None:
        result = await self.db.execute(
            select(ReviewQueue).where(ReviewQueue.id == review_id)
        )
        return result.scalar_one_or_none()

    async def create_review_item(
        self,
        *,
        batch_id: UUID,
        invoice_id: UUID | None,
        review_reason: str,
        assigned_to: UUID | None = None,
    ) -> ReviewQueue:
        item = ReviewQueue(
            batch_id=batch_id,
            invoice_id=invoice_id,
            review_reason=review_reason,
            status="PENDING",
            assigned_to=assigned_to,
        )
        self.db.add(item)
        await self.db.flush()
        return item

    async def list_review_items(self) -> list[ReviewQueue]:
        result = await self.db.execute(
            select(ReviewQueue).order_by(ReviewQueue.created_at.desc())
        )
        return list(result.scalars().all())

    async def update_review_item(self, item: ReviewQueue) -> ReviewQueue:
        await self.db.flush()
        return item
