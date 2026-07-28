from sqlalchemy.ext.asyncio import AsyncSession


class SessionMixin:
    """Shared transaction helpers for repositories backed by a single session."""

    db: AsyncSession

    async def commit(self) -> None:
        await self.db.commit()

    async def rollback(self) -> None:
        await self.db.rollback()
