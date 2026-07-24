from uuid import UUID

from src.core.exceptions.business_exceptions import (
    PurchaseOrderNotFoundException,
    SourcePdfNotFoundException,
)
from src.core.storage.po_document_storage import get_po_document_storage
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.purchase_order import PurchaseOrder
from src.data.models.postgres.purchase_order_item import PurchaseOrderItem
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository


class PurchaseOrderService:
    """Service for purchase order read/query operations."""

    def __init__(
        self,
        purchase_order_repository: PurchaseOrderRepository,
        invoice_repository: InvoiceRepository,
    ):
        self.purchase_order_repository = purchase_order_repository
        self.invoice_repository = invoice_repository

    async def list_purchase_orders(
        self,
        *,
        customer_id: UUID | None = None,
        status: str | None = None,
        search: str | None = None,
        po_date_from=None,
        po_date_to=None,
        total_amount_min: float | None = None,
        total_amount_max: float | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[PurchaseOrder], int]:
        return await self.purchase_order_repository.list_purchase_orders(
            customer_id=customer_id,
            status=status,
            search=search,
            po_date_from=po_date_from,
            po_date_to=po_date_to,
            total_amount_min=total_amount_min,
            total_amount_max=total_amount_max,
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
            offset=offset,
        )

    async def get_linked_invoice_counts(
        self, po_ids: list[UUID]
    ) -> dict[UUID, int]:
        return await self.purchase_order_repository.count_linked_invoices_by_po_ids(
            po_ids
        )

    async def get_linked_grn_counts(self, po_ids: list[UUID]) -> dict[UUID, int]:
        return await self.purchase_order_repository.count_linked_grns_by_po_ids(po_ids)

    async def get_purchase_order(self, po_id: UUID) -> PurchaseOrder:
        purchase_order = await self.purchase_order_repository.get_by_id(po_id)
        if not purchase_order:
            raise PurchaseOrderNotFoundException(
                f"Purchase order with ID {po_id} not found."
            )
        return purchase_order

    async def get_purchase_order_items(self, po_id: UUID) -> list[PurchaseOrderItem]:
        await self.get_purchase_order(po_id)
        return await self.purchase_order_repository.get_items(po_id)

    async def get_linked_invoices(self, po_id: UUID) -> list[Invoice]:
        await self.get_purchase_order(po_id)
        return await self.invoice_repository.list_by_po_id(po_id)

    async def get_source_pdf(self, po_id: UUID) -> tuple[bytes, str]:
        purchase_order = await self.get_purchase_order(po_id)
        if not purchase_order.source_file_path:
            raise SourcePdfNotFoundException(
                f"Purchase order {po_id} has no source PDF."
            )
        storage = get_po_document_storage()
        if not storage.exists(purchase_order.source_file_path):
            raise SourcePdfNotFoundException(
                f"Source PDF for purchase order {po_id} is missing from storage."
            )
        content = storage.read_bytes(purchase_order.source_file_path)
        filename = purchase_order.source_file_name or "purchase-order.pdf"
        return content, filename
