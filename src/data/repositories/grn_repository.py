from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.data.models.postgres.goods_receipt_note import GoodsReceiptNote
from src.data.models.postgres.goods_receipt_note_item import GoodsReceiptNoteItem


class GrnRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, grn_id: UUID) -> GoodsReceiptNote | None:
        result = await self.db.execute(
            select(GoodsReceiptNote)
            .options(selectinload(GoodsReceiptNote.items))
            .where(
                GoodsReceiptNote.id == grn_id,
                GoodsReceiptNote.is_deleted.is_(False),
            )
        )
        return result.scalar_one_or_none()

    async def find_by_grn_number(
        self,
        grn_number: str,
        *,
        include_deleted: bool = False,
    ) -> list[GoodsReceiptNote]:
        """Return GRNs matching grn_number (duplicate guard)."""
        query = select(GoodsReceiptNote).where(
            GoodsReceiptNote.grn_number == grn_number
        )
        if not include_deleted:
            query = query.where(GoodsReceiptNote.is_deleted.is_(False))
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def list_grns(
        self,
        *,
        status: str | None = None,
        search: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[GoodsReceiptNote]:
        query = (
            select(GoodsReceiptNote)
            .options(selectinload(GoodsReceiptNote.items))
            .where(GoodsReceiptNote.is_deleted.is_(False))
        )
        if status:
            query = query.where(GoodsReceiptNote.status == status)
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.where(
                or_(
                    GoodsReceiptNote.grn_number.ilike(term),
                    GoodsReceiptNote.po_number.ilike(term),
                )
            )
        query = (
            query.order_by(GoodsReceiptNote.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self.db.execute(query)
        return list(result.scalars().unique().all())

    async def list_by_po_id(self, po_id: UUID) -> list[GoodsReceiptNote]:
        result = await self.db.execute(
            select(GoodsReceiptNote)
            .options(selectinload(GoodsReceiptNote.items))
            .where(
                GoodsReceiptNote.po_id == po_id,
                GoodsReceiptNote.is_deleted.is_(False),
            )
            .order_by(GoodsReceiptNote.created_at.desc())
        )
        return list(result.scalars().all())

    async def count_linked_by_po_ids(self, po_ids: list[UUID]) -> dict[UUID, int]:
        if not po_ids:
            return {}

        result = await self.db.execute(
            select(GoodsReceiptNote.po_id, func.count(GoodsReceiptNote.id))
            .where(
                GoodsReceiptNote.po_id.in_(po_ids),
                GoodsReceiptNote.is_deleted.is_(False),
            )
            .group_by(GoodsReceiptNote.po_id)
        )
        counts = {row[0]: int(row[1]) for row in result.all()}
        return {po_id: counts.get(po_id, 0) for po_id in po_ids}

    async def create_grn(
        self,
        *,
        grn_number: str,
        grn_date,
        po_number: str | None = None,
        po_id: UUID | None = None,
        notes: str | None = None,
        status: str = "UNLINKED",
        batch_id: UUID | None = None,
        source_file_path: str | None = None,
        source_file_name: str | None = None,
    ) -> GoodsReceiptNote:
        grn = GoodsReceiptNote(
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
        self.db.add(grn)
        await self.db.flush()
        return grn

    async def create_item(
        self,
        *,
        grn_id: UUID,
        description: str,
        quantity: float,
    ) -> GoodsReceiptNoteItem:
        item = GoodsReceiptNoteItem(
            grn_id=grn_id,
            description=description,
            quantity=quantity,
        )
        self.db.add(item)
        await self.db.flush()
        return item

    async def get_items(self, grn_id: UUID) -> list[GoodsReceiptNoteItem]:
        result = await self.db.execute(
            select(GoodsReceiptNoteItem).where(
                GoodsReceiptNoteItem.grn_id == grn_id,
                GoodsReceiptNoteItem.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())

    async def update_grn(self, grn: GoodsReceiptNote) -> GoodsReceiptNote:
        await self.db.flush()
        return grn
