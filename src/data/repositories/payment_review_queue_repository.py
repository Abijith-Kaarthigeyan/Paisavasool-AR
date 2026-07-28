from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from src.data.models.postgres.customer import Customer
from src.data.models.postgres.payment import Payment
from src.data.models.postgres.payment_review_queue import PaymentReviewQueue
from src.data.repositories.list_query import apply_allowlisted_sort, count_filtered

PAYMENT_REVIEW_SORT_COLUMNS = {
    "created_at": PaymentReviewQueue.created_at,
    "confidence": PaymentReviewQueue.confidence,
    "status": PaymentReviewQueue.status,
    "review_reason": PaymentReviewQueue.review_reason,
}


class PaymentReviewQueueRepository:
    """Repository class for managing database operations on the PaymentReviewQueue entity."""

    def __init__(self, db: AsyncSession):
        """Initializes the repository with a database session.

        Args:
            db: The SQLAlchemy AsyncSession.
        """
        self.db = db

    async def get_by_id(self, review_id: UUID) -> PaymentReviewQueue | None:
        """Retrieves a review item by its ID.

        Args:
            review_id: Unique identifier.

        Returns:
            The PaymentReviewQueue item or None if not found/deleted.
        """
        result = await self.db.execute(
            select(PaymentReviewQueue)
            .options(
                joinedload(PaymentReviewQueue.payment).joinedload(Payment.customer)
            )
            .where(
                PaymentReviewQueue.id == review_id,
                PaymentReviewQueue.is_deleted.is_(False),
            )
        )
        return result.scalar_one_or_none()

    async def create_review_item(
        self,
        *,
        payment_id: UUID,
        review_reason: str,
        confidence: float,
        assigned_to: UUID | None = None,
    ) -> PaymentReviewQueue:
        """Pushes a new payment matching workflow record to the human review queue.

        Args:
            payment_id: The UUID of the payment.
            review_reason: Description of matching ambiguity.
            confidence: Evaluated confidence score.
            assigned_to: User ID assigned.

        Returns:
            The created PaymentReviewQueue entity.
        """
        item = PaymentReviewQueue(
            payment_id=payment_id,
            review_reason=review_reason,
            confidence=confidence,
            status="PENDING",
            assigned_to=assigned_to,
        )
        self.db.add(item)
        await self.db.flush()
        return item

    async def list_pending(self) -> list[PaymentReviewQueue]:
        """Lists all active pending payment reviews.

        Returns:
            A list of PaymentReviewQueue records in status PENDING.
        """
        result = await self.db.execute(
            select(PaymentReviewQueue)
            .options(
                joinedload(PaymentReviewQueue.payment).joinedload(Payment.customer)
            )
            .where(
                PaymentReviewQueue.status == "PENDING",
                PaymentReviewQueue.is_deleted.is_(False),
            )
            .order_by(PaymentReviewQueue.created_at.desc())
        )
        return list(result.scalars().all())

    def _apply_filters(
        self,
        query,
        *,
        status: str | None = None,
        reason: str | None = None,
        search: str | None = None,
        confidence: str | None = None,
    ):
        query = query.where(PaymentReviewQueue.is_deleted.is_(False))

        if status:
            query = query.where(PaymentReviewQueue.status == status)
        if reason:
            query = query.where(PaymentReviewQueue.review_reason == reason)
        if confidence == "high":
            query = query.where(PaymentReviewQueue.confidence >= 80)
        elif confidence == "medium":
            query = query.where(
                PaymentReviewQueue.confidence >= 50,
                PaymentReviewQueue.confidence < 80,
            )
        elif confidence == "low":
            query = query.where(PaymentReviewQueue.confidence < 50)

        if search and search.strip():
            term = f"%{search.strip()}%"
            query = (
                query.join(PaymentReviewQueue.payment)
                .outerjoin(Payment.customer)
                .where(
                    or_(
                        PaymentReviewQueue.review_reason.ilike(term),
                        Customer.customer_name.ilike(term),
                        Customer.customer_code.ilike(term),
                    )
                )
            )

        return query

    async def list_all(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        status: str | None = None,
        reason: str | None = None,
        search: str | None = None,
        confidence: str | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
    ) -> tuple[list[PaymentReviewQueue], int]:
        """Lists payment reviews with optional filters, sorted by creation date descending."""
        query = select(PaymentReviewQueue).options(
            joinedload(PaymentReviewQueue.payment).joinedload(Payment.customer)
        )
        query = self._apply_filters(
            query,
            status=status,
            reason=reason,
            search=search,
            confidence=confidence,
        )
        total = await count_filtered(self.db, query)
        query = apply_allowlisted_sort(
            query,
            sort_by=sort_by,
            sort_order=sort_order,
            columns=PAYMENT_REVIEW_SORT_COLUMNS,
            default=PaymentReviewQueue.created_at,
        )
        query = query.limit(limit).offset(offset)
        result = await self.db.execute(query)
        return list(result.scalars().unique().all()), total

    async def list_distinct_reasons(self) -> list[str]:
        """Returns distinct review reasons for filter dropdowns."""
        result = await self.db.execute(
            select(PaymentReviewQueue.review_reason)
            .where(PaymentReviewQueue.is_deleted.is_(False))
            .distinct()
            .order_by(PaymentReviewQueue.review_reason)
        )
        return [row[0] for row in result.all() if row[0]]

    async def update_status(
        self, review_id: UUID, status: str
    ) -> PaymentReviewQueue | None:
        """Updates the status of a review item.

        Args:
            review_id: UUID of the review.
            status: Target status (APPROVED, REJECTED).

        Returns:
            The updated PaymentReviewQueue item or None.
        """
        item = await self.get_by_id(review_id)
        if item:
            item.status = status
            await self.db.flush()
        return item
