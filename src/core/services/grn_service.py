from uuid import UUID

from src.core.exceptions.business_exceptions import (
    GoodsReceiptNoteNotFoundException,
    PurchaseOrderNotFoundException,
    SourcePdfNotFoundException,
)
from src.core.storage.grn_document_storage import get_grn_document_storage
from src.data.models.postgres.goods_receipt_note import GoodsReceiptNote
from src.data.repositories.grn_repository import GrnRepository
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository


class GrnService:
    """Service for GRN read/query operations."""

    def __init__(
        self,
        grn_repository: GrnRepository,
        purchase_order_repository: PurchaseOrderRepository | None = None,
    ):
        self.grn_repository = grn_repository
        self.purchase_order_repository = purchase_order_repository

    async def get_grn(self, grn_id: UUID) -> GoodsReceiptNote:
        grn = await self.grn_repository.get_by_id(grn_id)
        if not grn:
            raise GoodsReceiptNoteNotFoundException(
                f"Goods receipt note with ID {grn_id} not found."
            )
        return grn

    async def list_grns(
        self,
        *,
        status: str | None = None,
        search: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[GoodsReceiptNote]:
        return await self.grn_repository.list_grns(
            status=status,
            search=search,
            limit=limit,
            offset=offset,
        )

    async def list_by_po_id(self, po_id: UUID) -> list[GoodsReceiptNote]:
        if self.purchase_order_repository is not None:
            purchase_order = await self.purchase_order_repository.get_by_id(po_id)
            if not purchase_order:
                raise PurchaseOrderNotFoundException(
                    f"Purchase order with ID {po_id} not found."
                )
        return await self.grn_repository.list_by_po_id(po_id)

    async def get_source_pdf(self, grn_id: UUID) -> tuple[bytes, str]:
        grn = await self.get_grn(grn_id)
        if not grn.source_file_path:
            raise SourcePdfNotFoundException(
                f"Goods receipt note {grn_id} has no source PDF."
            )
        storage = get_grn_document_storage()
        if not storage.exists(grn.source_file_path):
            raise SourcePdfNotFoundException(
                f"Source PDF for goods receipt note {grn_id} is missing from storage."
            )
        content = storage.read_bytes(grn.source_file_path)
        filename = grn.source_file_name or "goods-receipt-note.pdf"
        return content, filename
