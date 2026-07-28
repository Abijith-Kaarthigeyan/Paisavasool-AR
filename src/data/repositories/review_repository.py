from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from src.data.models.postgres.review_queue import ReviewQueue


class ReviewRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, review_id: UUID) -> ReviewQueue | None:
        result = await self.db.execute(
            select(ReviewQueue)
            .options(joinedload(ReviewQueue.invoice))
            .where(ReviewQueue.id == review_id)
        )
        return result.unique().scalar_one_or_none()

    async def create_review_item(
        self,
        *,
        batch_id: UUID,
        invoice_id: UUID | None,
        review_reason: str,
        assigned_to: UUID | None = None,
        batch_file_id: UUID | None = None,
        proposed_invoice_json: dict | None = None,
    ) -> ReviewQueue:
        item = ReviewQueue(
            batch_id=batch_id,
            invoice_id=invoice_id,
            review_reason=review_reason,
            status="PENDING",
            assigned_to=assigned_to,
            batch_file_id=batch_file_id,
            proposed_invoice_json=proposed_invoice_json,
        )
        self.db.add(item)
        await self.db.flush()
        return item

    async def list_review_items(self) -> list[ReviewQueue]:
        result = await self.db.execute(
            select(ReviewQueue).order_by(ReviewQueue.created_at.desc())
        )
        return list(result.scalars().all())

    async def list_by_batch_id(
        self,
        batch_id: UUID,
        *,
        status: str | None = None,
    ) -> list[ReviewQueue]:
        query = select(ReviewQueue).where(ReviewQueue.batch_id == batch_id)
        if status:
            query = query.where(ReviewQueue.status == status)
        query = query.order_by(ReviewQueue.created_at.desc())
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update_status(
        self,
        review_id: UUID,
        status: str,
        *,
        resolved_by: UUID | None = None,
        resolved_at=None,
        resolution_notes: str | None = None,
    ) -> ReviewQueue | None:
        item = await self.get_by_id(review_id)
        if not item:
            return None
        item.status = status
        if resolved_by is not None:
            item.resolved_by = resolved_by
        if resolved_at is not None:
            item.resolved_at = resolved_at
        if resolution_notes is not None:
            item.resolution_notes = resolution_notes
        await self.db.flush()
        return item

    async def update_review_item(self, item: ReviewQueue) -> ReviewQueue:
        await self.db.flush()
        return item
