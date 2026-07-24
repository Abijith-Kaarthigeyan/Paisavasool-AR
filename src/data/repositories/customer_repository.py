import re
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.core.services.invoice_status_resolver import InvoiceStatusResolver
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.customer_alias import CustomerAlias
from src.data.models.postgres.invoice import Invoice
from src.data.repositories.list_query import apply_allowlisted_sort, count_filtered

CUSTOMER_SORT_COLUMNS = {
    "customer_name": Customer.customer_name,
    "customer_code": Customer.customer_code,
    "created_at": Customer.created_at,
}


class CustomerRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, customer_id: UUID) -> Customer | None:
        result = await self.db.execute(
            select(Customer)
            .options(selectinload(Customer.aliases))
            .where(Customer.id == customer_id, Customer.is_deleted.is_(False))
        )
        return result.scalar_one_or_none()

    def _apply_list_filters(
        self,
        query,
        *,
        search: str | None = None,
    ):
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.where(
                or_(
                    Customer.customer_name.ilike(term),
                    Customer.customer_code.ilike(term),
                    Customer.email.ilike(term),
                )
            )
        return query

    async def list_all(
        self,
        *,
        search: str | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[Customer], int]:
        query = (
            select(Customer)
            .options(selectinload(Customer.aliases))
            .where(Customer.is_deleted.is_(False))
        )
        query = self._apply_list_filters(query, search=search)
        total = await count_filtered(self.db, query)
        # Default sort stays customer_name asc (existing behavior); an explicit
        # sort_by without sort_order falls back to desc like other list endpoints.
        effective_sort_order = sort_order or ("asc" if not sort_by else "desc")
        query = apply_allowlisted_sort(
            query,
            sort_by=sort_by,
            sort_order=effective_sort_order,
            columns=CUSTOMER_SORT_COLUMNS,
            default=Customer.customer_name,
        )
        query = query.limit(limit).offset(offset)
        result = await self.db.execute(query)
        return list(result.scalars().unique().all()), total

    async def get_by_code(self, customer_code: str) -> Customer | None:
        result = await self.db.execute(
            select(Customer).where(
                Customer.customer_code == customer_code, Customer.is_deleted.is_(False)
            )
        )
        return result.scalar_one_or_none()

    async def get_by_name(self, customer_name: str) -> Customer | None:
        # Match case-insensitive and stripped
        name_clean = customer_name.strip().upper()
        result = await self.db.execute(
            select(Customer).where(
                func.upper(Customer.customer_name) == name_clean,
                Customer.is_deleted.is_(False),
            )
        )
        return result.scalars().first()

    async def get_by_alias(self, alias_name: str) -> Customer | None:
        alias_clean = alias_name.strip().upper()
        result = await self.db.execute(
            select(Customer)
            .join(CustomerAlias)
            .where(
                func.upper(CustomerAlias.alias_name) == alias_clean,
                Customer.is_deleted.is_(False),
            )
        )
        return result.scalars().first()

    async def find_compatible_by_name(self, customer_name: str) -> Customer | None:
        """Find a customer whose name tokens are a subset/superset of the query.

        Example: "GOOGLE" matches "GOOGLE INDIA" and vice versa.
        Requires at least one shared token of length >= 3 to avoid weak matches.
        Prefers the more specific (longer) name when multiple candidates exist.
        """
        query_tokens = {
            token for token in customer_name.strip().upper().split() if token
        }
        if not query_tokens:
            return None

        result = await self.db.execute(
            select(Customer).where(Customer.is_deleted.is_(False))
        )
        candidates: list[Customer] = []
        for customer in result.scalars().all():
            customer_tokens = {
                token
                for token in (customer.customer_name or "").upper().split()
                if token
            }
            if not customer_tokens:
                continue
            if not (
                query_tokens <= customer_tokens or customer_tokens <= query_tokens
            ):
                continue
            shared = query_tokens & customer_tokens
            if not any(len(token) >= 3 for token in shared):
                continue
            candidates.append(customer)

        if not candidates:
            return None

        candidates.sort(
            key=lambda c: (len(c.customer_name or ""), c.customer_name or ""),
            reverse=True,
        )
        return candidates[0]

    async def create_customer(
        self,
        *,
        customer_name: str,
        email: str | None = None,
        phone: str | None = None,
        billing_address: str | None = None,
    ) -> Customer:
        # Generate customer code
        customer_code = await self.generate_next_customer_code()
        customer = Customer(
            customer_name=customer_name,
            customer_code=customer_code,
            email=email,
            phone=phone,
            billing_address=billing_address,
        )
        self.db.add(customer)
        await self.db.flush()
        return customer

    async def create_customer_alias(
        self, customer_id: UUID, alias_name: str
    ) -> CustomerAlias:
        alias = CustomerAlias(
            customer_id=customer_id,
            alias_name=alias_name.strip().upper(),
        )
        self.db.add(alias)
        await self.db.flush()
        return alias

    async def generate_next_customer_code(self) -> str:
        # Find maximum existing customer code format CUST-XXXXXX
        # Retrieve all candidate codes matching CUST-% to parse safely in Python
        result = await self.db.execute(
            select(Customer.customer_code).where(Customer.customer_code.like("CUST-%"))
        )
        codes = result.scalars().all()

        max_num = 0
        for code in codes:
            try:
                if re.match(r"^CUST-\d{6}$", code):
                    seq_part = code.split("-")[1]
                    num = int(seq_part)
                    if num > max_num:
                        max_num = num
            except Exception:
                continue

        next_num = (max_num + 1) % 1000000
        if next_num == 0:
            next_num = 1
        return f"CUST-{next_num:06d}"

    async def get_customers_with_open_invoices(self) -> list[Customer]:
        """Retrieves customers who have open outstanding invoices.

        Returns:
            A list of Customer entities.
        """
        query = (
            select(Customer)
            .options(selectinload(Customer.aliases))
            .join(Invoice, Invoice.customer_id == Customer.id)
            .where(
                Invoice.status.in_(InvoiceStatusResolver.OPEN_INVOICE_STATUSES),
                Invoice.outstanding_amount > 0,
                Invoice.is_deleted.is_(False),
                Customer.is_deleted.is_(False),
            )
            .distinct()
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update_customer(self, customer: Customer) -> Customer:
        await self.db.flush()
        return customer
