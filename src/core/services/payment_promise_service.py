from datetime import date, datetime
from uuid import UUID

from src.core.exceptions.business_exceptions import (
    CollectionCaseNotFoundException,
    PromiseValidationException,
)
from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.data.models.postgres.payment_promise import PaymentPromise
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.payment_promise_repository import PaymentPromiseRepository


class PaymentPromiseService:
    """Service handling logic for payment promises."""

    def __init__(
        self,
        promise_repo: PaymentPromiseRepository,
        case_repo: CollectionCaseRepository,
        activity_service: CollectionActivityService,
        audit_service: AuditService,
    ):
        self.promise_repo = promise_repo
        self.case_repo = case_repo
        self.activity_service = activity_service
        self.audit_service = audit_service

    async def create_promise(
        self,
        *,
        collection_case_id: UUID,
        promised_amount: float | None = None,
        promised_date: date,
        today: date,
        performed_by: UUID | None = None,
        notes: str | None = None,
        source_metadata: dict | None = None,
    ) -> PaymentPromise:
        """Create and validate a promise to pay commitment.

        Args:
            collection_case_id: The collection case ID.
            promised_amount: Amount promised.
            promised_date: Promised payment date.
            today: Today's date for validation.
            performed_by: User ID of the performer.
            notes: Optional activity notes override.
            source_metadata: Optional extra audit metadata (e.g. email intake id).

        Returns:
            The created PaymentPromise.
        """
        case = await self.case_repo.get_by_id(collection_case_id)
        if not case:
            raise CollectionCaseNotFoundException("Collection case not found.")

        outstanding = float(case.invoice.outstanding_amount)
        if promised_amount is None:
            promised_amount = outstanding

        if promised_amount <= 0:
            raise PromiseValidationException(
                "Promised amount must be greater than zero."
            )

        if promised_amount > outstanding:
            raise PromiseValidationException(
                f"Promised amount ({promised_amount}) cannot exceed invoice outstanding amount ({outstanding})."
            )

        if promised_date < today:
            raise PromiseValidationException("Promised date cannot be in the past.")

        # Check if there is already an active promise
        existing_active = await self.promise_repo.get_active_by_case_id(
            collection_case_id
        )
        if existing_active:
            # We fail or soft delete the previous active promise depending on policy.
            # "Finance users may record customer promises." If they record a new one, let's mark the old active one as broken or delete it.
            # To be simple and clean, let's mark it as is_deleted to replace it.
            existing_active.is_deleted = True
            existing_active.deleted_at = datetime.now()
            existing_active.deleted_by = performed_by
            await self.promise_repo.update_promise(existing_active)

        # Create new active promise
        promise = await self.promise_repo.create_promise(
            collection_case_id=collection_case_id,
            promised_amount=promised_amount,
            promised_date=promised_date,
            status="ACTIVE",
        )

        # Transition Case status to PROMISED.
        # "OPEN -> IN_PROGRESS -> PROMISED"
        # We update status to PROMISED.
        case.status = "PROMISED"
        await self.case_repo.update_collection_case(case)

        # Log activities & audits
        activity_notes = notes or (
            f"Promise created for amount {promised_amount} by date {promised_date}."
        )
        await self.activity_service.create_activity(
            collection_case_id=collection_case_id,
            activity_type="PROMISE_CREATED",
            notes=activity_notes,
            performed_by=performed_by,
        )

        audit_metadata: dict = {
            "promised_amount": promised_amount,
            "promised_date": str(promised_date),
        }
        if source_metadata:
            audit_metadata.update(source_metadata)

        await self.audit_service.log_event(
            action="PROMISE_CREATED",
            entity_type="CollectionCase",
            entity_id=collection_case_id,
            user_id=performed_by or UUID("00000000-0000-0000-0000-000000000001"),
            metadata=audit_metadata,
        )

        return promise

    async def list_all_promises(self) -> list[PaymentPromise]:
        return await self.promise_repo.list_all()

    async def get_promise_by_id(self, promise_id: UUID) -> PaymentPromise | None:
        return await self.promise_repo.get_by_id(promise_id)
