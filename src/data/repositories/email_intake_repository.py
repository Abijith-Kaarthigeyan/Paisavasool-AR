from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.email_intake import EmailIntake
from src.data.repositories.session_mixin import SessionMixin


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

    async def list_manual_review(
        self, limit: int = 100, offset: int = 0
    ) -> list[EmailIntake]:
        """Lists email intake records that require manual human review.

        Args:
            limit: Page limit.
            offset: Offset cursor.

        Returns:
            A list of EmailIntake records.
        """
        result = await self.db.execute(
            select(EmailIntake)
            .where(EmailIntake.routing_status == "MANUAL_REVIEW")
            .order_by(EmailIntake.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())
