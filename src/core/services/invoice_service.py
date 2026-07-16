from uuid import UUID

from src.core.exceptions.business_exceptions import InvoiceNotFoundException
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_item import InvoiceItem
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository
from src.schemas.invoice import InvoiceResponse
from src.schemas.purchase_order import PurchaseOrderSummary


class InvoiceService:
    """Service for invoice read/query operations."""

    def __init__(
        self,
        invoice_repository: InvoiceRepository,
        purchase_order_repository: PurchaseOrderRepository | None = None,
    ):
        self.invoice_repository = invoice_repository
        self.purchase_order_repository = purchase_order_repository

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

    async def get_invoice_detail(self, invoice_id: UUID) -> InvoiceResponse:
        invoice = await self.get_invoice(invoice_id)
        purchase_order = None
        if invoice.po_id and self.purchase_order_repository:
            po = await self.purchase_order_repository.get_by_id(invoice.po_id)
            if po:
                purchase_order = PurchaseOrderSummary.model_validate(po)

        # Avoid lazy-loading invoice.purchase_order during validation.
        from sqlalchemy import inspect as sa_inspect

        state = sa_inspect(invoice)
        payload = {
            attr.key: getattr(invoice, attr.key) for attr in state.mapper.column_attrs
        }
        payload["customer"] = (
            None if "customer" in state.unloaded else invoice.customer
        )
        payload["purchase_order"] = purchase_order
        return InvoiceResponse.model_validate(payload)

    async def get_invoice_items(self, invoice_id: UUID) -> list[InvoiceItem]:
        await self.get_invoice(invoice_id)
        return await self.invoice_repository.get_invoice_items(invoice_id)
