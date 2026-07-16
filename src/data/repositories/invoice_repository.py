from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from src.core.services.invoice_status_resolver import InvoiceStatusResolver
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_item import InvoiceItem


class InvoiceRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, invoice_id: UUID) -> Invoice | None:
        result = await self.db.execute(
            select(Invoice)
            .options(joinedload(Invoice.customer))
            .where(Invoice.id == invoice_id, Invoice.is_deleted.is_(False))
        )
        return result.scalar_one_or_none()

    async def get_by_number(self, invoice_number: str) -> Invoice | None:
        result = await self.db.execute(
            select(Invoice).where(
                Invoice.invoice_number == invoice_number, Invoice.is_deleted.is_(False)
            )
        )
        return result.scalar_one_or_none()

    async def create_invoice(
        self,
        *,
        invoice_number: str,
        customer_id: UUID,
        invoice_date: str,
        due_date: str,
        currency: str,
        subtotal_amount: float,
        tax_amount: float,
        total_amount: float,
        batch_id: UUID,
        po_number: str | None = None,
        po_id: UUID | None = None,
    ) -> Invoice:
        invoice = Invoice(
            invoice_number=invoice_number,
            customer_id=customer_id,
            invoice_date=invoice_date,
            due_date=due_date,
            currency=currency,
            subtotal_amount=subtotal_amount,
            tax_amount=tax_amount,
            total_amount=total_amount,
            outstanding_amount=total_amount,
            status="PENDING",
            batch_id=batch_id,
            po_number=po_number,
            po_id=po_id,
        )
        self.db.add(invoice)
        await self.db.flush()
        return invoice

    async def find_unlinked_by_customer_and_po_number(
        self,
        customer_id: UUID,
        po_number: str,
    ) -> list[Invoice]:
        """Return invoices with matching customer + po_number and no po_id set."""
        result = await self.db.execute(
            select(Invoice).where(
                Invoice.customer_id == customer_id,
                Invoice.po_number == po_number,
                Invoice.po_id.is_(None),
                Invoice.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())

    async def find_unlinked_by_po_number(self, po_number: str) -> list[Invoice]:
        """Return unlinked invoices matching po_number across all customers."""
        result = await self.db.execute(
            select(Invoice).where(
                Invoice.po_number == po_number,
                Invoice.po_id.is_(None),
                Invoice.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())

    async def create_invoice_item(
        self,
        *,
        invoice_id: UUID,
        description: str,
        quantity: float,
        unit_price: float,
        amount: float,
    ) -> InvoiceItem:
        item = InvoiceItem(
            invoice_id=invoice_id,
            description=description,
            quantity=quantity,
            unit_price=unit_price,
            amount=amount,
        )
        self.db.add(item)
        await self.db.flush()
        return item

    async def list_invoices(
        self,
        *,
        customer_id: UUID | None = None,
        status: str | None = None,
        search: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Invoice]:
        query = (
            select(Invoice)
            .options(joinedload(Invoice.customer))
            .where(Invoice.is_deleted.is_(False))
        )
        if customer_id:
            query = query.where(Invoice.customer_id == customer_id)
        if status:
            if status == "PENDING":
                query = query.where(
                    or_(
                        Invoice.status == "PENDING",
                        and_(
                            Invoice.status == "OVERDUE",
                            Invoice.outstanding_amount >= Invoice.total_amount,
                        ),
                    )
                )
            elif status == "PARTIALLY_PAID":
                query = query.where(
                    or_(
                        Invoice.status == "PARTIALLY_PAID",
                        and_(
                            Invoice.status == "OVERDUE",
                            Invoice.outstanding_amount < Invoice.total_amount,
                        ),
                    )
                )
            else:
                query = query.where(Invoice.status == status)
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.outerjoin(Invoice.customer).where(
                or_(
                    Invoice.invoice_number.ilike(term),
                    Customer.customer_name.ilike(term),
                )
            )
        query = query.order_by(Invoice.created_at.desc()).limit(limit).offset(offset)
        result = await self.db.execute(query)
        return list(result.scalars().unique().all())

    async def list_by_po_id(self, po_id: UUID) -> list[Invoice]:
        result = await self.db.execute(
            select(Invoice)
            .options(joinedload(Invoice.customer))
            .where(Invoice.po_id == po_id, Invoice.is_deleted.is_(False))
            .order_by(Invoice.created_at.desc())
        )
        return list(result.scalars().unique().all())

    async def get_invoice_items(self, invoice_id: UUID) -> list[InvoiceItem]:
        result = await self.db.execute(
            select(InvoiceItem).where(
                InvoiceItem.invoice_id == invoice_id, InvoiceItem.is_deleted.is_(False)
            )
        )
        return list(result.scalars().all())

    async def replace_invoice_items(
        self, invoice_id: UUID, items: list[dict]
    ) -> list[InvoiceItem]:
        """Soft-deletes existing items and creates new line items."""
        existing = await self.get_invoice_items(invoice_id)
        now = datetime.now(UTC)
        for item in existing:
            item.is_deleted = True
            item.deleted_at = now

        created: list[InvoiceItem] = []
        for row in items:
            created.append(
                await self.create_invoice_item(
                    invoice_id=invoice_id,
                    description=str(row.get("description", "")),
                    quantity=float(row.get("quantity", 0)),
                    unit_price=float(row.get("unit_price", 0)),
                    amount=float(row.get("amount", 0)),
                )
            )
        return created

    async def update_invoice(self, invoice: Invoice) -> Invoice:
        await self.db.flush()
        return invoice

    async def get_open_invoices_by_customer(self, customer_id: UUID) -> list[Invoice]:
        """Retrieves outstanding (pending/partially paid) invoices for a customer.

        Args:
            customer_id: The UUID of the customer.

        Returns:
            A list of open Invoice entities.
        """
        result = await self.db.execute(
            select(Invoice)
            .options(selectinload(Invoice.customer))
            .where(
                Invoice.customer_id == customer_id,
                Invoice.status.in_(InvoiceStatusResolver.OPEN_INVOICE_STATUSES),
                Invoice.outstanding_amount > 0,
                Invoice.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())

    async def list_open_for_aging(self) -> list[Invoice]:
        """Lists invoices eligible for daily aging calculations."""
        result = await self.db.execute(
            select(Invoice).where(
                Invoice.status.in_(["PENDING", "PARTIALLY_PAID"]),
                Invoice.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())

    async def reconcile_fully_paid_statuses(
        self, *, invoice_id: UUID | None = None
    ) -> int:
        """Bulk-fix invoices with zero outstanding but a non-PAID status."""
        conditions = [
            Invoice.is_deleted.is_(False),
            Invoice.status.in_(["PARTIALLY_PAID", "PENDING", "OVERDUE"]),
            Invoice.outstanding_amount <= InvoiceStatusResolver.EPSILON,
        ]
        if invoice_id is not None:
            conditions.append(Invoice.id == invoice_id)

        result = await self.db.execute(
            update(Invoice)
            .where(*conditions)
            .values(status="PAID", outstanding_amount=0.0)
        )
        await self.db.flush()
        return result.rowcount or 0

    async def list_all_open_invoices(self) -> list[Invoice]:
        """Lists all open invoices with outstanding balance across customers."""
        result = await self.db.execute(
            select(Invoice)
            .options(selectinload(Invoice.customer))
            .where(
                Invoice.status.in_(InvoiceStatusResolver.OPEN_INVOICE_STATUSES),
                Invoice.outstanding_amount > 0,
                Invoice.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())
