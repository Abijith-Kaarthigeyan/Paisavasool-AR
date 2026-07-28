from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.reminder_template import ReminderTemplate


class ReminderTemplateRepository:
    """Repository class for DB access to ReminderTemplate."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, template_id: UUID) -> ReminderTemplate | None:
        """Fetch a template by its ID."""
        result = await self.db.execute(
            select(ReminderTemplate).where(ReminderTemplate.id == template_id)
        )
        return result.scalar_one_or_none()

    async def get_by_bucket(self, aging_bucket: str) -> ReminderTemplate | None:
        """Fetch template for an aging bucket."""
        result = await self.db.execute(
            select(ReminderTemplate).where(
                ReminderTemplate.aging_bucket == aging_bucket
            )
        )
        return result.scalars().first()

    async def create_template(
        self,
        *,
        aging_bucket: str,
        template_name: str,
        subject: str,
        body: str,
    ) -> ReminderTemplate:
        """Create a new template."""
        template = ReminderTemplate(
            aging_bucket=aging_bucket,
            template_name=template_name,
            subject=subject,
            body=body,
        )
        self.db.add(template)
        await self.db.flush()
        return template
