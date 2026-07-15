from uuid import UUID

from src.core.exceptions.business_exceptions import InvoiceNotFoundException
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_item import InvoiceItem
from src.data.repositories.invoice_repository import InvoiceRepository


class InvoiceService:
    """Service for invoice read/query operations."""

    def __init__(self, invoice_repository: InvoiceRepository):
        self.invoice_repository = invoice_repository

    async def list_invoices(
        self,
        *,
        customer_id: UUID | None = None,
        status: str | None = None,
        search: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Invoice]:
        await self.invoice_repository.reconcile_fully_paid_statuses()
        return await self.invoice_repository.list_invoices(
            customer_id=customer_id,
            status=status,
            search=search,
            limit=limit,
            offset=offset,
        )

    async def get_invoice(self, invoice_id: UUID) -> Invoice:
        await self.invoice_repository.reconcile_fully_paid_statuses(
            invoice_id=invoice_id
        )
        invoice = await self.invoice_repository.get_by_id(invoice_id)
        if not invoice:
            raise InvoiceNotFoundException(f"Invoice with ID {invoice_id} not found.")
        return invoice

    async def get_invoice_items(self, invoice_id: UUID) -> list[InvoiceItem]:
        await self.get_invoice(invoice_id)
        return await self.invoice_repository.get_invoice_items(invoice_id)
