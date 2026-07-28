from datetime import date
from uuid import UUID

from src.core.services.po_link_service import PoLinkService
from src.data.models.postgres.purchase_order import PurchaseOrder
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository
from src.observability.logging.logger import logger


class PurchaseOrderCreationService:
    def __init__(
        self,
        purchase_order_repository: PurchaseOrderRepository,
        po_link_service: PoLinkService | None = None,
    ):
        self.purchase_order_repository = purchase_order_repository
        self.po_link_service = po_link_service

    async def create_purchase_order(
        self,
        *,
        po_number: str,
        customer_id: UUID,
        po_date: date,
        currency: str,
        subtotal_amount: float,
        tax_amount: float,
        total_amount: float,
        batch_id: UUID,
        status: str = "OPEN",
        source_file_path: str | None = None,
        source_file_name: str | None = None,
        requested_delivery_date: date | None = None,
    ) -> PurchaseOrder:
        """Creates a purchase order and backfills invoice links when configured."""
        logger.info(
            "Creating purchase order %s for customer %s", po_number, customer_id
        )
        purchase_order = await self.purchase_order_repository.create_purchase_order(
            po_number=po_number,
            customer_id=customer_id,
            po_date=po_date,
            currency=currency,
            subtotal_amount=subtotal_amount,
            tax_amount=tax_amount,
            total_amount=total_amount,
            batch_id=batch_id,
            status=status,
            source_file_path=source_file_path,
            source_file_name=source_file_name,
            requested_delivery_date=requested_delivery_date,
        )

        if self.po_link_service is not None:
            await self.po_link_service.link_invoices_for_po(purchase_order)

        return purchase_order
