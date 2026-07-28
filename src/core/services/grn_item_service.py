from typing import Any
from uuid import UUID

from src.data.models.postgres.goods_receipt_note_item import GoodsReceiptNoteItem
from src.data.repositories.grn_repository import GrnRepository
from src.observability.logging.logger import logger


class GrnItemService:
    def __init__(self, grn_repository: GrnRepository):
        self.grn_repository = grn_repository

    async def create_items(
        self,
        grn_id: UUID,
        items_data: list[dict[str, Any]],
    ) -> list[GoodsReceiptNoteItem]:
        """Creates line items for a goods receipt note."""
        created_items: list[GoodsReceiptNoteItem] = []
        if not items_data:
            logger.info("No GRN items to create for GRN ID: %s", grn_id)
            return created_items

        logger.info("Creating %d items for GRN ID: %s", len(items_data), grn_id)
        for item in items_data:
            created_item = await self.grn_repository.create_item(
                grn_id=grn_id,
                description=item.get("description", ""),
                quantity=float(item.get("quantity", 1.0)),
            )
            created_items.append(created_item)
        return created_items
