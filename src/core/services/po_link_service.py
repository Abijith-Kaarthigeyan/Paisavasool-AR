from uuid import UUID

from src.core.exceptions.business_exceptions import (
    InvoiceNotFoundException,
    PoLinkValidationException,
    PurchaseOrderNotFoundException,
)
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.purchase_order import PurchaseOrder
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository
from src.observability.logging.logger import logger


class PoLinkService:
    """Links invoices to purchase orders by (customer_id, po_number).

    Never auto-creates invoices from POs. Linking is opt-in when both sides
    already exist and the match is unambiguous.

    When the same-customer match fails (OCR often creates near-duplicate
    customers like GOOGLE vs GOOGLE INDIA), falls back to a unique po_number
    match across customers.
    """

    def __init__(
        self,
        purchase_order_repository: PurchaseOrderRepository,
        invoice_repository: InvoiceRepository | None = None,
    ):
        self.purchase_order_repository = purchase_order_repository
        self.invoice_repository = invoice_repository

    async def try_link_invoice(self, invoice: Invoice) -> Invoice:
        """Set invoice.po_id when exactly one matching PO exists.

        - No po_number → no-op
        - Already linked → no-op
        - 0 same-customer matches → try unique global po_number match
        - 1 match → set po_id
        - >1 matches → skip and log (no silent link)
        """
        if not invoice.po_number:
            return invoice

        if invoice.po_id is not None:
            return invoice

        matches = await self.purchase_order_repository.find_by_customer_and_po_number(
            invoice.customer_id,
            invoice.po_number,
        )

        if len(matches) == 0:
            matches = await self.purchase_order_repository.find_by_po_number(
                invoice.po_number
            )
            if len(matches) == 1:
                logger.warning(
                    "Linking invoice %s to PO %s by unique po_number despite "
                    "customer mismatch (invoice_customer=%s, po_customer=%s)",
                    invoice.invoice_number,
                    matches[0].id,
                    invoice.customer_id,
                    matches[0].customer_id,
                )
            elif len(matches) == 0:
                logger.info(
                    "No purchase order found for invoice %s "
                    "(customer_id=%s, po_number=%s)",
                    invoice.invoice_number,
                    invoice.customer_id,
                    invoice.po_number,
                )
                return invoice
            else:
                logger.warning(
                    "Ambiguous purchase order match for invoice %s "
                    "(po_number=%s, global_matches=%s); skipping link",
                    invoice.invoice_number,
                    invoice.po_number,
                    len(matches),
                )
                return invoice
        elif len(matches) > 1:
            logger.warning(
                "Ambiguous purchase order match for invoice %s "
                "(customer_id=%s, po_number=%s, matches=%s); skipping link",
                invoice.invoice_number,
                invoice.customer_id,
                invoice.po_number,
                len(matches),
            )
            return invoice

        invoice.po_id = matches[0].id
        await self.purchase_order_repository.db.flush()
        await self._refresh_po_status(matches[0].id)
        logger.info(
            "Linked invoice %s to purchase order %s (po_number=%s)",
            invoice.invoice_number,
            matches[0].id,
            invoice.po_number,
        )
        return invoice

    async def link_invoices_for_po(self, purchase_order: PurchaseOrder) -> int:
        """Backfill invoice.po_id for invoices matching this PO.

        Finds invoices with the same (customer_id, po_number) where po_id is null
        and links them. If none, falls back to unique po_number matches across
        customers (handles OCR customer-name drift).
        """
        if self.invoice_repository is None:
            logger.warning(
                "Invoice repository not configured; skipping reverse link for PO %s",
                purchase_order.id,
            )
            return 0

        invoices = (
            await self.invoice_repository.find_unlinked_by_customer_and_po_number(
                purchase_order.customer_id,
                purchase_order.po_number,
            )
        )

        if not invoices:
            invoices = await self.invoice_repository.find_unlinked_by_po_number(
                purchase_order.po_number
            )
            if invoices:
                logger.warning(
                    "Linking %d invoice(s) to PO %s by unique po_number despite "
                    "customer mismatch (po_customer=%s)",
                    len(invoices),
                    purchase_order.id,
                    purchase_order.customer_id,
                )

        if not invoices:
            logger.info(
                "No unlinked invoices found for PO %s (customer_id=%s, po_number=%s)",
                purchase_order.id,
                purchase_order.customer_id,
                purchase_order.po_number,
            )
            return 0

        for invoice in invoices:
            invoice.po_id = purchase_order.id

        await self.purchase_order_repository.db.flush()
        await self._refresh_po_status(purchase_order.id)
        logger.info(
            "Linked %d invoice(s) to purchase order %s (po_number=%s)",
            len(invoices),
            purchase_order.id,
            purchase_order.po_number,
        )
        return len(invoices)

    async def manual_link_invoice(
        self,
        *,
        po_id: UUID,
        invoice_id: UUID,
    ) -> dict:
        """Manually link an invoice to a PO with customer and PO-number guardrails."""
        if self.invoice_repository is None:
            raise PoLinkValidationException("Invoice repository not configured")

        purchase_order = await self.purchase_order_repository.get_by_id(po_id)
        if not purchase_order:
            raise PurchaseOrderNotFoundException(
                f"Purchase order with ID {po_id} not found."
            )

        invoice = await self.invoice_repository.get_by_id(invoice_id)
        if not invoice:
            raise InvoiceNotFoundException(f"Invoice with ID {invoice_id} not found.")

        if invoice.customer_id != purchase_order.customer_id:
            logger.warning(
                "Manual link across customers: invoice %s customer=%s, PO %s customer=%s",
                invoice.id,
                invoice.customer_id,
                purchase_order.id,
                purchase_order.customer_id,
            )

        if invoice.po_id is not None and invoice.po_id != purchase_order.id:
            raise PoLinkValidationException(
                "Invoice is already linked to a different purchase order"
            )

        if invoice.po_number and invoice.po_number != purchase_order.po_number:
            raise PoLinkValidationException(
                "Invoice PO number does not match the purchase order"
            )

        already_linked = invoice.po_id == purchase_order.id
        if not already_linked:
            if not invoice.po_number:
                invoice.po_number = purchase_order.po_number
            invoice.po_id = purchase_order.id
            await self.purchase_order_repository.db.flush()

        purchase_order = await self._refresh_po_status(purchase_order.id)
        return {
            "po_id": purchase_order.id,
            "invoice_id": invoice.id,
            "linked": not already_linked,
            "po_status": purchase_order.status,
        }

    async def _refresh_po_status(self, po_id: UUID) -> PurchaseOrder:
        """Recompute PO status from linked invoice coverage of PO total.

        OPEN when no invoices are linked; PARTIALLY_INVOICED when linked
        totals are below the PO total; FULLY_INVOICED when linked totals
        cover (or exceed) the PO total within 0.01 tolerance.
        """
        purchase_order = await self.purchase_order_repository.get_by_id(po_id)
        if not purchase_order:
            return purchase_order

        linked_count = await self.purchase_order_repository.count_linked_invoices(po_id)
        if linked_count == 0:
            target_status = "OPEN"
        else:
            linked_sum = (
                await self.purchase_order_repository.sum_linked_invoice_totals(po_id)
            )
            po_total = float(purchase_order.total_amount)
            if linked_sum + 0.01 < po_total:
                target_status = "PARTIALLY_INVOICED"
            else:
                target_status = "FULLY_INVOICED"

        if purchase_order.status == target_status:
            return purchase_order
        return await self.purchase_order_repository.update_status(
            purchase_order, target_status
        )
