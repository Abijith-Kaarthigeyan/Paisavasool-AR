from uuid import UUID

from src.data.models.postgres.collection_activity import CollectionActivity
from src.data.repositories.collection_activity_repository import (
    CollectionActivityRepository,
)


class CollectionActivityService:
    """Service to handle business logic for CollectionActivity logging."""

    def __init__(self, activity_repo: CollectionActivityRepository):
        self.activity_repo = activity_repo

    async def create_activity(
        self,
        *,
        collection_case_id: UUID,
        activity_type: str,
        notes: str | None = None,
        performed_by: UUID | None = None,
    ) -> CollectionActivity | None:
        """Create a collection activity log, checking for duplicates.

        Args:
            collection_case_id: The collection case ID.
            activity_type: Type of collection action.
            notes: Explanatory notes.
            performed_by: User ID of the performer.

        Returns:
            The created CollectionActivity, or None if skipped due to idempotency rules.
        """
        idempotent_activities = {
            "PROMISE_BROKEN",
            "PROMISE_FULFILLED",
            "PAYMENT_RECEIVED",
            "CASE_CLOSED",
            "ESCALATED",
            "AGING_BUCKET_CHANGED",
        }

        if activity_type in idempotent_activities:
            exists = await self.activity_repo.check_identical_exists(
                collection_case_id=collection_case_id,
                activity_type=activity_type,
                notes=notes,
            )
            if exists:
                return None

        return await self.activity_repo.create_activity(
            collection_case_id=collection_case_id,
            activity_type=activity_type,
            notes=notes,
            performed_by=performed_by,
        )
