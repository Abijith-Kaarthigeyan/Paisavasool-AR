from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.audit_log import AuditLog
from src.data.repositories.session_mixin import SessionMixin


class AuditRepository(SessionMixin):
    def __init__(self, db: AsyncSession):
        self.db = db

    async def record_audit(
        self,
        *,
        entity_type: str,
        entity_id: UUID,
        action: str,
        user_id: UUID,
        metadata: dict | None = None,
    ) -> AuditLog:
        log = AuditLog(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            user_id=user_id,
            metadata_json=metadata,
        )
        self.db.add(log)
        await self.db.flush()
        return log
