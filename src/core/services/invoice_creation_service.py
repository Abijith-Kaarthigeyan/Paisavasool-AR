from datetime import date
from uuid import UUID

from src.core.services.aging_calculation_service import AgingCalculationService
from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.po_link_service import PoLinkService
from src.data.models.postgres.invoice import Invoice
from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.observability.logging.logger import logger


class InvoiceCreationService:
    def __init__(
        self,
        invoice_repository: InvoiceRepository,
        collection_case_service: CollectionCaseService | None = None,
        aging_snapshot_repository: AgingSnapshotRepository | None = None,
        po_link_service: PoLinkService | None = None,
    ):
        self.invoice_repository = invoice_repository
        self.collection_case_service = collection_case_service
        self.aging_snapshot_repository = aging_snapshot_repository
        self.po_link_service = po_link_service

    async def create_invoice(
        self,
        *,
        invoice_number: str,
        customer_id: UUID,
        invoice_date: date,
        due_date: date,
        currency: str,
        subtotal_amount: float,
        tax_amount: float,
        total_amount: float,
        batch_id: UUID,
        po_number: str | None = None,
        today: date | None = None,
    ) -> Invoice:
        """Creates an invoice in the system.

        Initial status is PENDING and outstanding_amount is set to total_amount.
        When a po_number is provided, attempts to link to an existing purchase order
        via PoLinkService (no silent link on ambiguous matches).
        When collection services are wired, also writes today's aging snapshot and
        creates a collection case immediately if the invoice is already overdue.
        The daily aging scheduler remains unchanged as an idempotent backfill.
        """
        logger.info("Creating invoice %s for customer %s", invoice_number, customer_id)
        invoice = await self.invoice_repository.create_invoice(
            invoice_number=invoice_number,
            customer_id=customer_id,
            invoice_date=invoice_date,
            due_date=due_date,
            currency=currency,
            subtotal_amount=subtotal_amount,
            tax_amount=tax_amount,
            total_amount=total_amount,
            batch_id=batch_id,
            po_number=po_number,
        )

        if self.po_link_service is not None:
            invoice = await self.po_link_service.try_link_invoice(invoice)

        await self._sync_collections_on_create(invoice, today=today)
        return invoice

    async def _sync_collections_on_create(
        self, invoice: Invoice, *, today: date | None = None
    ) -> None:
        """Write aging snapshot and ensure an overdue collection case exists."""
        if (
            self.aging_snapshot_repository is None
            and self.collection_case_service is None
        ):
            return

        evaluation_date = today or date.today()
        bucket = AgingCalculationService.calculate_bucket(
            invoice.due_date, evaluation_date
        )

        if self.aging_snapshot_repository is not None:
            await self.aging_snapshot_repository.create_or_update_snapshot(
                snapshot_date=evaluation_date,
                customer_id=invoice.customer_id,
                invoice_id=invoice.id,
                outstanding_amount=float(invoice.outstanding_amount),
                aging_bucket=bucket,
            )

        if self.collection_case_service is not None:
            case = await self.collection_case_service.ensure_case_for_overdue_invoice(
                invoice_id=invoice.id,
                customer_id=invoice.customer_id,
                due_date=invoice.due_date,
                outstanding_amount=float(invoice.outstanding_amount),
                today=evaluation_date,
            )
            if case:
                logger.info(
                    "Collection case %s created/ensured for overdue invoice %s",
                    case.id,
                    invoice.invoice_number,
                )
