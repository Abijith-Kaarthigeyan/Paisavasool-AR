from datetime import date
from uuid import UUID

from src.data.models.postgres.invoice import Invoice
from src.data.repositories.invoice_repository import InvoiceRepository
from src.observability.logging.logger import logger


class InvoiceCreationService:
    def __init__(self, invoice_repository: InvoiceRepository):
        self.invoice_repository = invoice_repository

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
    ) -> Invoice:
        """Creates an invoice in the system.

        Initial status is PENDING and outstanding_amount is set to total_amount.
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
        )
        return invoice
