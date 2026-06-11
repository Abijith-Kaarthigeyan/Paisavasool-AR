from uuid import UUID

from src.data.models.postgres.review_queue import ReviewQueue
from src.data.repositories.review_repository import ReviewRepository
from src.observability.logging.logger import logger


class ReviewService:
    def __init__(self, review_repository: ReviewRepository):
        self.review_repository = review_repository

    async def create_review_item(
        self,
        *,
        batch_id: UUID,
        invoice_id: UUID | None,
        review_reason: str,
        assigned_to: UUID | None = None,
    ) -> ReviewQueue:
        """Pushes an invoice or extraction failure to the review queue."""
        logger.info(
            "Creating review item in queue: batch_id=%s, invoice_id=%s, reason=%s",
            batch_id,
            invoice_id,
            review_reason,
        )
        return await self.review_repository.create_review_item(
            batch_id=batch_id,
            invoice_id=invoice_id,
            review_reason=review_reason,
            assigned_to=assigned_to,
        )

    async def list_review_queue(self) -> list[ReviewQueue]:
        """Lists all items in the review queue."""
        return await self.review_repository.list_review_items()
