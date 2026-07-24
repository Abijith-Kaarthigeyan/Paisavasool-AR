from datetime import datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.email_intake import EmailIntake
from src.data.repositories.list_query import apply_allowlisted_sort, count_filtered
from src.data.repositories.session_mixin import SessionMixin

EMAIL_INTAKE_SORT_COLUMNS = {
    "created_at": EmailIntake.created_at,
    "customer_email": EmailIntake.customer_email,
    "classification": EmailIntake.classification,
    "confidence": EmailIntake.confidence,
}


class EmailIntakeRepository(SessionMixin):
    """Repository class for handling database persistence operations for the EmailIntake model."""

    def __init__(self, db: AsyncSession):
        """Initializes the repository with a database session.

        Args:
            db: SQLAlchemy asynchronous session.
        """
        self.db = db

    async def get_by_id(self, intake_id: UUID) -> EmailIntake | None:
        """Retrieves an email intake record by its unique ID.

        Args:
            intake_id: The UUID of the record.

        Returns:
            The EmailIntake record if found, otherwise None.
        """
        result = await self.db.execute(
            select(EmailIntake).where(EmailIntake.id == intake_id)
        )
        return result.scalar_one_or_none()

    async def get_by_message_id(self, message_id: str) -> EmailIntake | None:
        """Retrieves an email intake record by its Gmail message identifier.

        Args:
            message_id: Gmail message identifier.

        Returns:
            The EmailIntake record if found, otherwise None.
        """
        result = await self.db.execute(
            select(EmailIntake).where(EmailIntake.message_id == message_id)
        )
        return result.scalar_one_or_none()

    async def create_intake(
        self,
        *,
        message_id: str,
        customer_email: str,
        email_subject: str | None = None,
        email_body: str | None = None,
        raw_content: str | None = None,
        gmail_thread_id: str | None = None,
        rfc_message_id: str | None = None,
        in_reply_to: str | None = None,
        email_references: str | None = None,
    ) -> EmailIntake:
        """Creates and persists a new EmailIntake record.

        Args:
            message_id: The Gmail message ID.
            customer_email: Sender email address.
            email_subject: Subject line.
            email_body: Body text.
            raw_content: Cleaned raw content.

        Returns:
            The created EmailIntake record.
        """
        intake = EmailIntake(
            message_id=message_id,
            customer_email=customer_email,
            email_subject=email_subject,
            email_body=email_body,
            raw_content=raw_content,
            gmail_thread_id=gmail_thread_id,
            rfc_message_id=rfc_message_id,
            in_reply_to=in_reply_to,
            email_references=email_references,
            routing_status="PENDING",
        )
        self.db.add(intake)
        await self.db.flush()
        return intake

    async def update_intake(self, intake: EmailIntake) -> EmailIntake:
        """Updates an existing EmailIntake record in the session context.

        Args:
            intake: The EmailIntake object to update.

        Returns:
            The updated EmailIntake object.
        """
        await self.db.flush()
        return intake

    async def refresh_intake(self, intake: EmailIntake) -> EmailIntake:
        """Reloads server-generated columns (e.g. updated_at) on the intake instance."""
        await self.db.refresh(intake)
        return intake

    def _apply_manual_review_filters(
        self,
        query,
        *,
        search: str | None = None,
        classification: str | None = None,
        created_at_from: datetime | None = None,
        created_at_to: datetime | None = None,
    ):
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.where(
                or_(
                    EmailIntake.customer_email.ilike(term),
                    EmailIntake.email_subject.ilike(term),
                )
            )
        if classification:
            query = query.where(EmailIntake.classification == classification)
        if created_at_from:
            query = query.where(EmailIntake.created_at >= created_at_from)
        if created_at_to:
            query = query.where(EmailIntake.created_at <= created_at_to)
        return query

    async def list_manual_review(
        self,
        *,
        search: str | None = None,
        classification: str | None = None,
        created_at_from: datetime | None = None,
        created_at_to: datetime | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[EmailIntake], int]:
        """Lists email intake records that require manual human review.

        Args:
            search: Filters by customer email or email subject.
            classification: Filters by classification result.
            created_at_from: Created-at range start.
            created_at_to: Created-at range end.
            sort_by: Allowlisted sort column.
            sort_order: Sort direction (asc/desc, default desc).
            limit: Page limit.
            offset: Offset cursor.

        Returns:
            A tuple of (EmailIntake records, total matching count).
        """
        query = select(EmailIntake).where(EmailIntake.routing_status == "MANUAL_REVIEW")
        query = self._apply_manual_review_filters(
            query,
            search=search,
            classification=classification,
            created_at_from=created_at_from,
            created_at_to=created_at_to,
        )
        total = await count_filtered(self.db, query)
        query = apply_allowlisted_sort(
            query,
            sort_by=sort_by,
            sort_order=sort_order,
            columns=EMAIL_INTAKE_SORT_COLUMNS,
            default=EmailIntake.created_at,
        )
        query = query.limit(limit).offset(offset)
        result = await self.db.execute(query)
        return list(result.scalars().all()), total
