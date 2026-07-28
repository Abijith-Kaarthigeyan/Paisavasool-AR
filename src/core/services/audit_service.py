from uuid import UUID

from src.data.models.postgres.audit_log import AuditLog
from src.data.repositories.audit_repository import AuditRepository
from src.observability.logging.logger import logger


class AuditService:
    def __init__(self, audit_repository: AuditRepository):
        self.audit_repository = audit_repository

    async def log_action(
        self,
        *,
        action: str,
        entity_type: str,
        entity_id: UUID,
        user_id: UUID,
        metadata: dict | None = None,
    ) -> AuditLog:
        """Logs an audit entry in the database and structured logger."""
        logger.info(
            "Audit Log [%s]: user=%s, entity=%s(%s), metadata=%s",
            action,
            user_id,
            entity_type,
            entity_id,
            metadata,
        )
        return await self.audit_repository.record_audit(
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            user_id=user_id,
            metadata=metadata,
        )

    async def log_event(
        self,
        *,
        action: str,
        entity_type: str,
        entity_id: UUID,
        user_id: UUID,
        metadata: dict | None = None,
    ) -> AuditLog:
        """Logs an audit event in the database and structured logger.

        Args:
            action: The action name.
            entity_type: The target entity type.
            entity_id: The ID of the target entity.
            user_id: The ID of the user performing the action.
            metadata: Additional metadata as a dictionary.

        Returns:
            The created AuditLog entity.
        """
        return await self.log_action(
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            user_id=user_id,
            metadata=metadata,
        )
