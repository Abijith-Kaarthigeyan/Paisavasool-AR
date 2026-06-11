from typing import Any
from uuid import UUID

from src.data.models.postgres.invoice_item import InvoiceItem
from src.data.repositories.invoice_repository import InvoiceRepository
from src.observability.logging.logger import logger


class InvoiceItemService:
    def __init__(self, invoice_repository: InvoiceRepository):
        self.invoice_repository = invoice_repository

    async def create_items(
        self,
        invoice_id: UUID,
        items_data: list[dict[str, Any]],
    ) -> list[InvoiceItem]:
        """Creates line items for an invoice.

        Allows 0 items if the list is empty.
        """
        created_items = []
        if not items_data:
            logger.info("No invoice items to create for invoice ID: %s", invoice_id)
            return created_items

        logger.info("Creating %d items for invoice ID: %s", len(items_data), invoice_id)
        for item in items_data:
            created_item = await self.invoice_repository.create_invoice_item(
                invoice_id=invoice_id,
                description=item.get("description", ""),
                quantity=float(item.get("quantity", 1.0)),
                unit_price=float(item.get("unit_price", 0.0)),
                amount=float(item.get("amount", 0.0)),
            )
            created_items.append(created_item)
        return created_items
