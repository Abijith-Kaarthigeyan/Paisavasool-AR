from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from src.data.models.postgres.collection_activity import CollectionActivity


class CollectionActivityRepository:
    """Repository class for DB access to CollectionActivity."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, activity_id: UUID) -> CollectionActivity | None:
        """Fetch a collection activity by its ID."""
        result = await self.db.execute(
            select(CollectionActivity)
            .options(joinedload(CollectionActivity.performer))
            .where(CollectionActivity.id == activity_id)
        )
        return result.scalar_one_or_none()

    async def create_activity(
        self,
        *,
        collection_case_id: UUID,
        activity_type: str,
        notes: str | None = None,
        performed_by: UUID | None = None,
    ) -> CollectionActivity:
        """Create a new collection activity."""
        activity = CollectionActivity(
            collection_case_id=collection_case_id,
            activity_type=activity_type,
            notes=notes,
            performed_by=performed_by,
        )
        self.db.add(activity)
        await self.db.flush()
        return activity

    async def list_by_case(
        self, collection_case_id: UUID, limit: int = 100, offset: int = 0
    ) -> list[CollectionActivity]:
        """List activities for a collection case."""
        result = await self.db.execute(
            select(CollectionActivity)
            .options(joinedload(CollectionActivity.performer))
            .where(CollectionActivity.collection_case_id == collection_case_id)
            .order_by(CollectionActivity.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def check_identical_exists(
        self, collection_case_id: UUID, activity_type: str, notes: str | None = None
    ) -> bool:
        """Check if an identical activity already exists to support idempotency rules."""
        query = select(CollectionActivity).where(
            CollectionActivity.collection_case_id == collection_case_id,
            CollectionActivity.activity_type == activity_type,
        )
        if notes is not None:
            query = query.where(CollectionActivity.notes == notes)

        result = await self.db.execute(query)
        return result.scalars().first() is not None
