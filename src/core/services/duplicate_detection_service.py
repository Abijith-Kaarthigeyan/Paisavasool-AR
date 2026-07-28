from src.core.exceptions.business_exceptions import DuplicateInvoiceException
from src.data.models.postgres.invoice import Invoice
from src.data.repositories.invoice_repository import InvoiceRepository
from src.observability.logging.logger import logger


class DuplicateDetectionService:
    def __init__(self, invoice_repository: InvoiceRepository):
        self.invoice_repository = invoice_repository

    async def find_existing(self, invoice_number: str) -> Invoice | None:
        """Returns the existing invoice for a normalized invoice number, if any."""
        return await self.invoice_repository.get_by_number(invoice_number)

    async def check_duplicate(self, invoice_number: str) -> None:
        """Checks if the invoice number already exists in the invoices table.

        Args:
            invoice_number: The normalized invoice number to check.

        Raises:
            DuplicateInvoiceException: If the invoice number is a duplicate.
        """
        existing = await self.invoice_repository.get_by_number(invoice_number)
        if existing:
            logger.warning("Duplicate invoice found: %s", invoice_number)
            raise DuplicateInvoiceException(
                f"Invoice number '{invoice_number}' already exists."
            )
