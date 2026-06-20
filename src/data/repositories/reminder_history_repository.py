from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from src.data.models.postgres.reminder_history import ReminderHistory


class ReminderHistoryRepository:
    """Repository class for DB access to ReminderHistory."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, reminder_id: UUID) -> ReminderHistory | None:
        """Fetch a reminder by its ID."""
        result = await self.db.execute(
            select(ReminderHistory)
            .options(joinedload(ReminderHistory.template))
            .where(ReminderHistory.id == reminder_id)
        )
        return result.scalar_one_or_none()

    async def create_reminder(
        self,
        *,
        collection_case_id: UUID,
        template_id: UUID,
        reminder_number: int,
        subject: str,
        body: str,
        status: str,
        scheduled_at: datetime,
        sent_to: str,
    ) -> ReminderHistory:
        """Create a new reminder history record."""
        reminder = ReminderHistory(
            collection_case_id=collection_case_id,
            template_id=template_id,
            reminder_number=reminder_number,
            subject=subject,
            body=body,
            status=status,
            scheduled_at=scheduled_at,
            sent_to=sent_to,
        )
        self.db.add(reminder)
        await self.db.flush()
        return reminder

    async def update_reminder(self, reminder: ReminderHistory) -> ReminderHistory:
        """Update existing reminder."""
        await self.db.flush()
        return reminder

    async def list_by_case(
        self, collection_case_id: UUID, limit: int = 100, offset: int = 0
    ) -> list[ReminderHistory]:
        """List reminders for a collection case."""
        result = await self.db.execute(
            select(ReminderHistory)
            .where(ReminderHistory.collection_case_id == collection_case_id)
            .order_by(ReminderHistory.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def list_all(
        self, limit: int = 100, offset: int = 0
    ) -> list[ReminderHistory]:
        """List all reminders."""
        result = await self.db.execute(
            select(ReminderHistory)
            .order_by(ReminderHistory.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def get_most_recent_for_case(
        self, collection_case_id: UUID
    ) -> ReminderHistory | None:
        """Get the most recent reminder history record for a case."""
        result = await self.db.execute(
            select(ReminderHistory)
            .where(ReminderHistory.collection_case_id == collection_case_id)
            .order_by(ReminderHistory.created_at.desc())
            .limit(1)
        )
        return result.scalars().first()

    async def get_reminder_count(self, collection_case_id: UUID) -> int:
        """Get the count of SENT or PENDING reminders for sequential numbering."""
        result = await self.db.execute(
            select(func.count(ReminderHistory.id)).where(
                ReminderHistory.collection_case_id == collection_case_id,
                ReminderHistory.status.in_(["SENT", "PENDING"]),
            )
        )
        return result.scalar() or 0

    async def cancel_pending_reminders(self, collection_case_id: UUID) -> int:
        """Cancel all pending reminders for a collection case."""
        query = (
            update(ReminderHistory)
            .where(
                ReminderHistory.collection_case_id == collection_case_id,
                ReminderHistory.status == "PENDING",
            )
            .values(status="CANCELLED", sent_at=None)
        )
        result = await self.db.execute(query)
        await self.db.flush()
        return result.rowcount
