from abc import ABC, abstractmethod
from datetime import datetime
from uuid import UUID

from src.core.exceptions.business_exceptions import CollectionCaseNotFoundException
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.reminder_service import ReminderService
from src.data.models.postgres.collection_case import CollectionCase
from src.data.repositories.collection_case_repository import CollectionCaseRepository


class DisputeIntegrationInterface(ABC):
    """Abstract interface contract for integration with the Dispute Service."""

    @abstractmethod
    async def flag_dispute(
        self, invoice_id: UUID, current_datetime: datetime
    ) -> CollectionCase:
        """Flag an invoice as disputed, suspending collections.

        Args:
            invoice_id: The UUID of the invoice.
            current_datetime: The date/time of the dispute event.
        """
        pass

    @abstractmethod
    async def resolve_dispute(
        self, invoice_id: UUID, current_datetime: datetime
    ) -> CollectionCase:
        """Resolve a dispute, resuming collection activities.

        Args:
            invoice_id: The UUID of the invoice.
            current_datetime: The date/time of the resolution event.
        """
        pass


class DisputeIntegrationService(DisputeIntegrationInterface):
    """Placeholder adapter implementation of DisputeIntegrationInterface."""

    def __init__(
        self,
        case_repo: CollectionCaseRepository,
        activity_service: CollectionActivityService,
        reminder_service: ReminderService,
    ):
        self.case_repo = case_repo
        self.activity_service = activity_service
        self.reminder_service = reminder_service

    async def flag_dispute(
        self, invoice_id: UUID, current_datetime: datetime
    ) -> CollectionCase:
        """Flag an invoice as disputed.

        Sets CollectionCase status to DISPUTED, suspends reminders, and logs activity.
        """
        case = await self.case_repo.get_active_by_invoice_id(invoice_id)
        if not case:
            raise CollectionCaseNotFoundException(
                "No active collection case found for this invoice."
            )

        # Update status to DISPUTED
        case.status = "DISPUTED"
        await self.case_repo.update_collection_case(case)

        # Update invoice status to DISPUTED in the database
        from src.data.repositories.invoice_repository import InvoiceRepository

        inv_repo = InvoiceRepository(self.case_repo.db)
        invoice = await inv_repo.get_by_id(invoice_id)
        if invoice:
            invoice.status = "DISPUTED"
            await inv_repo.update_invoice(invoice)

        # Cancel pending reminders
        await self.reminder_service.cancel_pending_reminders(case.id)

        # Create activity log
        await self.activity_service.create_activity(
            collection_case_id=case.id,
            activity_type="DISPUTE_CREATED",
            notes="Dispute registered on the invoice. Collection activities suspended.",
        )

        return case

    async def resolve_dispute(
        self, invoice_id: UUID, current_datetime: datetime
    ) -> CollectionCase:
        """Resolve a dispute.

        Resets CollectionCase status back to IN_PROGRESS so collections can resume.
        """
        case = await self.case_repo.get_active_by_invoice_id(invoice_id)
        if not case:
            raise CollectionCaseNotFoundException(
                "No active collection case found for this invoice."
            )

        # Re-open or set status to IN_PROGRESS
        case.status = "IN_PROGRESS"
        await self.case_repo.update_collection_case(case)

        # Update invoice status back to its appropriate active state
        from src.data.repositories.invoice_repository import InvoiceRepository

        inv_repo = InvoiceRepository(self.case_repo.db)
        invoice = await inv_repo.get_by_id(invoice_id)
        if invoice:
            today = current_datetime.date()
            if invoice.due_date < today:
                invoice.status = "OVERDUE"
            elif float(invoice.outstanding_amount) >= float(invoice.total_amount):
                invoice.status = "PENDING"
            elif float(invoice.outstanding_amount) > 0:
                invoice.status = "PARTIALLY_PAID"
            else:
                invoice.status = "PAID"
            await inv_repo.update_invoice(invoice)

        # Create activity log
        await self.activity_service.create_activity(
            collection_case_id=case.id,
            activity_type="FOLLOW_UP",
            notes="Dispute resolved. Collection activities resumed.",
        )

        return case
