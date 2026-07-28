from uuid import UUID

from src.core.exceptions.business_exceptions import InvoiceNotFoundException
from src.core.services.invoice_status_resolver import InvoiceStatusResolver
from src.data.models.postgres.invoice import Invoice
from src.data.repositories.invoice_repository import InvoiceRepository
from src.observability.logging.logger import logger


class InvoiceDomainService:
    def __init__(self, invoice_repository: InvoiceRepository):
        self.invoice_repository = invoice_repository

    async def _get_invoice(self, invoice_id: UUID) -> Invoice:
        invoice = await self.invoice_repository.get_by_id(invoice_id)
        if not invoice:
            raise InvoiceNotFoundException(f"Invoice with ID {invoice_id} not found.")
        return invoice

    async def mark_paid(self, invoice_id: UUID) -> Invoice:
        """Transitions invoice status to PAID and sets outstanding_amount to 0."""
        invoice = await self._get_invoice(invoice_id)
        logger.info("Transitioning invoice %s to PAID", invoice.invoice_number)
        invoice.status = "PAID"
        invoice.outstanding_amount = 0.0
        return await self.invoice_repository.update_invoice(invoice)

    async def mark_partially_paid(
        self, invoice_id: UUID, outstanding_amount: float
    ) -> Invoice:
        """Transitions invoice status to PARTIALLY_PAID and updates outstanding_amount.

        When the remaining balance is effectively zero, transitions to PAID instead.
        """
        invoice = await self._get_invoice(invoice_id)
        normalized = InvoiceStatusResolver.normalize_outstanding(outstanding_amount)
        if normalized <= InvoiceStatusResolver.EPSILON:
            logger.info(
                "Invoice %s outstanding is ~0 after payment; marking PAID",
                invoice.invoice_number,
            )
            invoice.status = "PAID"
            invoice.outstanding_amount = 0.0
            return await self.invoice_repository.update_invoice(invoice)

        logger.info(
            "Transitioning invoice %s to PARTIALLY_PAID", invoice.invoice_number
        )
        invoice.status = "PARTIALLY_PAID"
        invoice.outstanding_amount = normalized
        return await self.invoice_repository.update_invoice(invoice)

    async def mark_disputed(self, invoice_id: UUID) -> Invoice:
        """Transitions invoice status to DISPUTED."""
        invoice = await self._get_invoice(invoice_id)
        logger.info("Transitioning invoice %s to DISPUTED", invoice.invoice_number)
        invoice.status = "DISPUTED"
        return await self.invoice_repository.update_invoice(invoice)

    async def mark_cancelled(self, invoice_id: UUID) -> Invoice:
        """Transitions invoice status to CANCELLED."""
        invoice = await self._get_invoice(invoice_id)
        logger.info("Transitioning invoice %s to CANCELLED", invoice.invoice_number)
        invoice.status = "CANCELLED"
        invoice.outstanding_amount = 0.0
        return await self.invoice_repository.update_invoice(invoice)

    async def mark_overdue(self, invoice_id: UUID) -> Invoice:
        """Transitions invoice status to OVERDUE."""
        invoice = await self._get_invoice(invoice_id)
        logger.info("Transitioning invoice %s to OVERDUE", invoice.invoice_number)
        invoice.status = "OVERDUE"
        return await self.invoice_repository.update_invoice(invoice)
