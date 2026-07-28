from typing import Any
from uuid import UUID

from src.data.models.postgres.purchase_order_item import PurchaseOrderItem
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository
from src.observability.logging.logger import logger


class PurchaseOrderItemService:
    def __init__(self, purchase_order_repository: PurchaseOrderRepository):
        self.purchase_order_repository = purchase_order_repository

    async def create_items(
        self,
        po_id: UUID,
        items_data: list[dict[str, Any]],
    ) -> list[PurchaseOrderItem]:
        """Creates line items for a purchase order."""
        created_items: list[PurchaseOrderItem] = []
        if not items_data:
            logger.info("No PO items to create for purchase order ID: %s", po_id)
            return created_items

        logger.info(
            "Creating %d items for purchase order ID: %s", len(items_data), po_id
        )
        for item in items_data:
            created_item = await self.purchase_order_repository.create_item(
                po_id=po_id,
                description=item.get("description", ""),
                quantity=float(item.get("quantity", 1.0)),
                unit_price=float(item.get("unit_price", 0.0)),
                amount=float(item.get("amount", 0.0)),
            )
            created_items.append(created_item)
        return created_items
