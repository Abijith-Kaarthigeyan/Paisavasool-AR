from datetime import date
from uuid import UUID

from src.core.services.grn_link_service import GrnLinkService
from src.data.models.postgres.goods_receipt_note import GoodsReceiptNote
from src.data.repositories.grn_repository import GrnRepository
from src.observability.logging.logger import logger


class GrnCreationService:
    def __init__(
        self,
        grn_repository: GrnRepository,
        grn_link_service: GrnLinkService | None = None,
    ):
        self.grn_repository = grn_repository
        self.grn_link_service = grn_link_service

    async def create_grn(
        self,
        *,
        grn_number: str,
        grn_date: date,
        po_number: str | None = None,
        notes: str | None = None,
        batch_id: UUID | None = None,
        source_file_path: str | None = None,
        source_file_name: str | None = None,
        auto_link: bool = True,
    ) -> GoodsReceiptNote:
        """Creates a GRN and optionally auto-links it by po_number."""
        logger.info("Creating goods receipt note %s", grn_number)

        po_id: UUID | None = None
        status = "UNLINKED"
        if auto_link and self.grn_link_service is not None:
            po_id, status = await self.grn_link_service.resolve_po_for_number(po_number)

        return await self.grn_repository.create_grn(
            grn_number=grn_number,
            grn_date=grn_date,
            po_number=po_number,
            po_id=po_id,
            notes=notes,
            status=status,
            batch_id=batch_id,
            source_file_path=source_file_path,
            source_file_name=source_file_name,
        )
