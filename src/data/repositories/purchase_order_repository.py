from datetime import date
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.data.models.postgres.customer import Customer
from src.data.models.postgres.purchase_order import PurchaseOrder
from src.data.models.postgres.purchase_order_item import PurchaseOrderItem
from src.data.repositories.list_query import apply_allowlisted_sort, count_filtered

PURCHASE_ORDER_SORT_COLUMNS = {
    "po_number": PurchaseOrder.po_number,
    "po_date": PurchaseOrder.po_date,
    "requested_delivery_date": PurchaseOrder.requested_delivery_date,
    "total_amount": PurchaseOrder.total_amount,
    "status": PurchaseOrder.status,
    "created_at": PurchaseOrder.created_at,
}


class PurchaseOrderRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, po_id: UUID) -> PurchaseOrder | None:
        result = await self.db.execute(
            select(PurchaseOrder)
            .options(selectinload(PurchaseOrder.customer))
            .where(PurchaseOrder.id == po_id, PurchaseOrder.is_deleted.is_(False))
        )
        return result.scalar_one_or_none()

    async def find_by_customer_and_po_number(
        self,
        customer_id: UUID,
        po_number: str,
        *,
        include_deleted: bool = False,
    ) -> list[PurchaseOrder]:
        """Return all POs matching customer_id + po_number.

        Normally at most one active row exists due to the partial unique index.
        Callers should treat len > 1 as ambiguous and avoid silent linking.
        """
        query = select(PurchaseOrder).where(
            PurchaseOrder.customer_id == customer_id,
            PurchaseOrder.po_number == po_number,
        )
        if not include_deleted:
            query = query.where(PurchaseOrder.is_deleted.is_(False))
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def find_by_po_number(
        self,
        po_number: str,
        *,
        include_deleted: bool = False,
    ) -> list[PurchaseOrder]:
        """Return active POs matching po_number across all customers."""
        query = select(PurchaseOrder).where(PurchaseOrder.po_number == po_number)
        if not include_deleted:
            query = query.where(PurchaseOrder.is_deleted.is_(False))
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def create_purchase_order(
        self,
        *,
        po_number: str,
        customer_id: UUID,
        po_date,
        currency: str,
        subtotal_amount: float,
        tax_amount: float,
        total_amount: float,
        batch_id: UUID | None = None,
        status: str = "OPEN",
        source_file_path: str | None = None,
        source_file_name: str | None = None,
        requested_delivery_date=None,
    ) -> PurchaseOrder:
        purchase_order = PurchaseOrder(
            po_number=po_number,
            customer_id=customer_id,
            po_date=po_date,
            requested_delivery_date=requested_delivery_date,
            currency=currency,
            subtotal_amount=subtotal_amount,
            tax_amount=tax_amount,
            total_amount=total_amount,
            status=status,
            batch_id=batch_id,
            source_file_path=source_file_path,
            source_file_name=source_file_name,
        )
        self.db.add(purchase_order)
        await self.db.flush()
        return purchase_order

    async def create_item(
        self,
        *,
        po_id: UUID,
        description: str,
        quantity: float,
        unit_price: float,
        amount: float,
    ) -> PurchaseOrderItem:
        item = PurchaseOrderItem(
            po_id=po_id,
            description=description,
            quantity=quantity,
            unit_price=unit_price,
            amount=amount,
        )
        self.db.add(item)
        await self.db.flush()
        return item

    def _apply_list_filters(
        self,
        query,
        *,
        customer_id: UUID | None = None,
        status: str | None = None,
        search: str | None = None,
        po_date_from: date | None = None,
        po_date_to: date | None = None,
        total_amount_min: float | None = None,
        total_amount_max: float | None = None,
    ):
        if customer_id:
            query = query.where(PurchaseOrder.customer_id == customer_id)
        if status:
            query = query.where(PurchaseOrder.status == status)
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.outerjoin(PurchaseOrder.customer).where(
                or_(
                    PurchaseOrder.po_number.ilike(term),
                    Customer.customer_name.ilike(term),
                )
            )
        if po_date_from:
            query = query.where(PurchaseOrder.po_date >= po_date_from)
        if po_date_to:
            query = query.where(PurchaseOrder.po_date <= po_date_to)
        if total_amount_min is not None:
            query = query.where(PurchaseOrder.total_amount >= total_amount_min)
        if total_amount_max is not None:
            query = query.where(PurchaseOrder.total_amount <= total_amount_max)
        return query

    async def list_purchase_orders(
        self,
        *,
        customer_id: UUID | None = None,
        status: str | None = None,
        search: str | None = None,
        po_date_from: date | None = None,
        po_date_to: date | None = None,
        total_amount_min: float | None = None,
        total_amount_max: float | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[PurchaseOrder], int]:
        query = (
            select(PurchaseOrder)
            .options(selectinload(PurchaseOrder.customer))
            .where(PurchaseOrder.is_deleted.is_(False))
        )
        query = self._apply_list_filters(
            query,
            customer_id=customer_id,
            status=status,
            search=search,
            po_date_from=po_date_from,
            po_date_to=po_date_to,
            total_amount_min=total_amount_min,
            total_amount_max=total_amount_max,
        )
        total = await count_filtered(self.db, query)
        query = apply_allowlisted_sort(
            query,
            sort_by=sort_by,
            sort_order=sort_order,
            columns=PURCHASE_ORDER_SORT_COLUMNS,
            default=PurchaseOrder.created_at,
        )
        query = query.limit(limit).offset(offset)
        result = await self.db.execute(query)
        return list(result.scalars().unique().all()), total

    async def get_items(self, po_id: UUID) -> list[PurchaseOrderItem]:
        result = await self.db.execute(
            select(PurchaseOrderItem).where(
                PurchaseOrderItem.po_id == po_id,
                PurchaseOrderItem.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())

    async def update_status(self, purchase_order: PurchaseOrder, status: str) -> PurchaseOrder:
        purchase_order.status = status
        await self.db.flush()
        return purchase_order

    async def count_linked_invoices(self, po_id: UUID) -> int:
        counts = await self.count_linked_invoices_by_po_ids([po_id])
        return counts.get(po_id, 0)

    async def count_linked_invoices_by_po_ids(
        self, po_ids: list[UUID]
    ) -> dict[UUID, int]:
        from src.data.models.postgres.invoice import Invoice

        if not po_ids:
            return {}

        result = await self.db.execute(
            select(Invoice.po_id, func.count(Invoice.id))
            .where(
                Invoice.po_id.in_(po_ids),
                Invoice.is_deleted.is_(False),
            )
            .group_by(Invoice.po_id)
        )
        counts = {row[0]: int(row[1]) for row in result.all()}
        return {po_id: counts.get(po_id, 0) for po_id in po_ids}

    async def count_linked_grns_by_po_ids(
        self, po_ids: list[UUID]
    ) -> dict[UUID, int]:
        from src.data.models.postgres.goods_receipt_note import GoodsReceiptNote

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

    async def sum_linked_invoice_totals(self, po_id: UUID) -> float:
        from src.data.models.postgres.invoice import Invoice

        result = await self.db.execute(
            select(func.coalesce(func.sum(Invoice.total_amount), 0.0)).where(
                Invoice.po_id == po_id,
                Invoice.is_deleted.is_(False),
            )
        )
        return float(result.scalar_one())
