from datetime import datetime
from uuid import UUID

from src.core.exceptions.business_exceptions import (
    CollectionCaseNotFoundException,
    EscalationException,
)
from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.data.models.postgres.collection_case import CollectionCase
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.user_repository import UserRepository


class EscalationService:
    """Service to handle collection case manager escalation rules."""

    def __init__(
        self,
        case_repo: CollectionCaseRepository,
        user_repo: UserRepository,
        activity_service: CollectionActivityService,
        audit_service: AuditService,
    ):
        self.case_repo = case_repo
        self.user_repo = user_repo
        self.activity_service = activity_service
        self.audit_service = audit_service

    async def escalate_case(
        self, collection_case_id: UUID, current_datetime: datetime
    ) -> CollectionCase:
        """Escalate a collection case to the assigned associate's manager.

        Args:
            collection_case_id: The collection case ID.
            current_datetime: The date/time of escalation.

        Returns:
            The escalated CollectionCase.
        """
        case = await self.case_repo.get_by_id(collection_case_id)
        if not case:
            raise CollectionCaseNotFoundException("Collection case not found.")

        # Idempotency check: If already escalated, skip processing
        if case.status == "ESCALATED":
            return case

        manager_id = None

        if case.assigned_to:
            # Determine associate's manager
            manager = await self.user_repo.get_manager_for_associate(case.assigned_to)
            manager_id = manager.id if manager else case.manager_id
        else:
            manager_id = case.manager_id

        # If no manager is found, log a warning/exception
        if not manager_id:
            # Look up any active manager as a fallback
            # (or leave it empty/raise if strict, but let's try to find a manager)
            raise EscalationException("No manager found to escalate case to.")

        # Store escalation metadata
        case.escalated_to_manager_id = manager_id
        case.escalated_at = current_datetime
        case.status = "ESCALATED"
        await self.case_repo.update_collection_case(case)

        # Create Collection Activity and Audit Event
        await self.activity_service.create_activity(
            collection_case_id=case.id,
            activity_type="ESCALATED",
            notes=f"Collection case escalated to manager (ID: {manager_id}) due to overdue status or broken promise.",
        )

        await self.audit_service.log_event(
            action="ESCALATED",
            entity_type="CollectionCase",
            entity_id=case.id,
            user_id=UUID("00000000-0000-0000-0000-000000000001"),
            metadata={"escalated_to_manager_id": str(manager_id)},
        )

        return case
