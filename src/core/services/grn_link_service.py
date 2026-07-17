from uuid import UUID

from src.core.exceptions.business_exceptions import (
    GoodsReceiptNoteNotFoundException,
    PurchaseOrderNotFoundException,
)
from src.data.models.postgres.goods_receipt_note import GoodsReceiptNote
from src.data.repositories.grn_repository import GrnRepository
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository
from src.observability.logging.logger import logger


class GrnLinkService:
    """Links goods receipt notes to purchase orders by extracted po_number.

    Auto-link only when exactly one matching PO exists (same uniqueness idea
    as PoLinkService). Zero or ambiguous matches leave the GRN UNLINKED.
    """

    def __init__(
        self,
        grn_repository: GrnRepository,
        purchase_order_repository: PurchaseOrderRepository,
    ):
        self.grn_repository = grn_repository
        self.purchase_order_repository = purchase_order_repository

    async def resolve_po_for_number(
        self, po_number: str | None
    ) -> tuple[UUID | None, str]:
        """Return (po_id, status) for auto-link.

        - Missing po_number → (None, UNLINKED)
        - Exactly one PO → (po_id, LINKED)
        - Zero or many POs → (None, UNLINKED)
        """
        if not po_number or not str(po_number).strip():
            return None, "UNLINKED"

        matches = await self.purchase_order_repository.find_by_po_number(po_number)
        if len(matches) == 1:
            logger.info(
                "Auto-linking GRN to purchase order %s (po_number=%s)",
                matches[0].id,
                po_number,
            )
            return matches[0].id, "LINKED"

        if len(matches) == 0:
            logger.info(
                "No purchase order found for GRN po_number=%s; leaving UNLINKED",
                po_number,
            )
        else:
            logger.warning(
                "Ambiguous purchase order match for GRN po_number=%s "
                "(matches=%s); leaving UNLINKED",
                po_number,
                len(matches),
            )
        return None, "UNLINKED"

    async def manual_link_grn(self, *, grn_id: UUID, po_id: UUID) -> dict:
        """Manually link an UNLINKED (or already linked) GRN to a PO."""
        grn = await self.grn_repository.get_by_id(grn_id)
        if not grn:
            raise GoodsReceiptNoteNotFoundException(
                f"Goods receipt note with ID {grn_id} not found."
            )

        purchase_order = await self.purchase_order_repository.get_by_id(po_id)
        if not purchase_order:
            raise PurchaseOrderNotFoundException(
                f"Purchase order with ID {po_id} not found."
            )

        if grn.po_number and grn.po_number != purchase_order.po_number:
            # Allow override but warn — OCR may have wrong PO number on GRN.
            logger.warning(
                "Manual GRN link: extracted po_number=%s differs from target PO %s",
                grn.po_number,
                purchase_order.po_number,
            )

        grn.po_id = po_id
        if not grn.po_number:
            grn.po_number = purchase_order.po_number
        grn.status = "LINKED"
        await self.grn_repository.update_grn(grn)
        await self.grn_repository.db.flush()

        return {
            "grn_id": grn.id,
            "po_id": po_id,
            "linked": True,
            "status": grn.status,
        }

    async def apply_auto_link(self, grn: GoodsReceiptNote) -> GoodsReceiptNote:
        """Set po_id/status on a newly created GRN from its po_number."""
        po_id, status = await self.resolve_po_for_number(grn.po_number)
        grn.po_id = po_id
        grn.status = status
        await self.grn_repository.update_grn(grn)
        return grn
