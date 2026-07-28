from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from src.data.models.postgres.collection_case import CollectionCase
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.payment_promise import PaymentPromise
from src.data.repositories.list_query import apply_allowlisted_sort, count_filtered
from src.data.repositories.session_mixin import SessionMixin

COLLECTION_CASE_SORT_COLUMNS = {
    "created_at": CollectionCase.created_at,
    "opened_at": CollectionCase.opened_at,
    "outstanding_amount_snapshot": CollectionCase.outstanding_amount_snapshot,
    "priority": CollectionCase.priority,
    "aging_bucket": CollectionCase.aging_bucket,
    "status": CollectionCase.status,
}


class CollectionCaseRepository(SessionMixin):
    """Repository class for DB access to CollectionCase."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, collection_case_id: UUID) -> CollectionCase | None:
        """Fetch a collection case by its ID."""
        result = await self.db.execute(
            select(CollectionCase)
            .options(
                joinedload(CollectionCase.invoice),
                joinedload(CollectionCase.customer),
                joinedload(CollectionCase.assigned_associate),
                joinedload(CollectionCase.manager_associate),
                joinedload(CollectionCase.escalated_manager),
                selectinload(CollectionCase.activities),
                selectinload(CollectionCase.promises),
                selectinload(CollectionCase.reminders),
            )
            .where(
                CollectionCase.id == collection_case_id,
                CollectionCase.is_deleted.is_(False),
            )
        )
        return result.scalar_one_or_none()

    async def get_active_by_invoice_id(self, invoice_id: UUID) -> CollectionCase | None:
        """Fetch active collection case for a given invoice."""
        result = await self.db.execute(
            select(CollectionCase).where(
                CollectionCase.invoice_id == invoice_id,
                CollectionCase.status != "CLOSED",
                CollectionCase.is_deleted.is_(False),
            )
        )
        return result.scalar_one_or_none()

    async def get_cases_by_invoice_id(self, invoice_id: UUID) -> list[CollectionCase]:
        """Fetch all collection cases for an invoice, newest first."""
        result = await self.db.execute(
            select(CollectionCase)
            .where(
                CollectionCase.invoice_id == invoice_id,
                CollectionCase.is_deleted.is_(False),
            )
            .order_by(CollectionCase.created_at.desc())
        )
        return list(result.scalars().all())

    async def create_collection_case(
        self,
        *,
        invoice_id: UUID,
        customer_id: UUID,
        outstanding_amount_snapshot: float,
        aging_bucket: str,
        priority: str,
        status: str = "OPEN",
        assigned_to: UUID | None = None,
        manager_id: UUID | None = None,
    ) -> CollectionCase:
        """Create a new collection case."""
        collection_case = CollectionCase(
            invoice_id=invoice_id,
            customer_id=customer_id,
            outstanding_amount_snapshot=outstanding_amount_snapshot,
            aging_bucket=aging_bucket,
            priority=priority,
            status=status,
            assigned_to=assigned_to,
            manager_id=manager_id,
        )
        self.db.add(collection_case)
        await self.db.flush()
        return collection_case

    async def update_collection_case(
        self, collection_case: CollectionCase
    ) -> CollectionCase:
        """Update existing collection case."""
        await self.db.flush()
        await self.db.refresh(collection_case)
        return collection_case

    def _apply_list_filters(
        self,
        query,
        *,
        status: str | None = None,
        priority: str | None = None,
        aging_bucket: str | None = None,
        customer_id: UUID | None = None,
        assigned_to: UUID | None = None,
        search: str | None = None,
        outstanding_amount_min: float | None = None,
        outstanding_amount_max: float | None = None,
        opened_at_from: date | None = None,
        opened_at_to: date | None = None,
        created_at_from: date | None = None,
        created_at_to: date | None = None,
    ):
        """Apply shared optional filters used by all collection case list methods."""
        if status:
            query = query.where(CollectionCase.status == status)
        if priority:
            query = query.where(CollectionCase.priority == priority)
        if aging_bucket:
            query = query.where(CollectionCase.aging_bucket == aging_bucket)
        if customer_id:
            query = query.where(CollectionCase.customer_id == customer_id)
        if assigned_to:
            query = query.where(CollectionCase.assigned_to == assigned_to)
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = (
                query.outerjoin(Customer, Customer.id == CollectionCase.customer_id)
                .outerjoin(Invoice, Invoice.id == CollectionCase.invoice_id)
                .where(
                    or_(
                        Customer.customer_name.ilike(term),
                        Invoice.invoice_number.ilike(term),
                    )
                )
            )
        if outstanding_amount_min is not None:
            query = query.where(
                CollectionCase.outstanding_amount_snapshot >= outstanding_amount_min
            )
        if outstanding_amount_max is not None:
            query = query.where(
                CollectionCase.outstanding_amount_snapshot <= outstanding_amount_max
            )
        if opened_at_from:
            query = query.where(CollectionCase.opened_at >= opened_at_from)
        if opened_at_to:
            query = query.where(CollectionCase.opened_at <= opened_at_to)
        if created_at_from:
            query = query.where(CollectionCase.created_at >= created_at_from)
        if created_at_to:
            query = query.where(CollectionCase.created_at <= created_at_to)
        return query

    async def _run_list_query(
        self,
        query,
        *,
        sort_by: str | None,
        sort_order: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[CollectionCase], int]:
        total = await count_filtered(self.db, query)
        query = apply_allowlisted_sort(
            query,
            sort_by=sort_by,
            sort_order=sort_order,
            columns=COLLECTION_CASE_SORT_COLUMNS,
            default=CollectionCase.created_at,
        )
        query = query.limit(limit).offset(offset)
        result = await self.db.execute(query)
        return list(result.scalars().unique().all()), total

    async def list_all_active(
        self,
        *,
        status: str | None = None,
        priority: str | None = None,
        aging_bucket: str | None = None,
        customer_id: UUID | None = None,
        assigned_to: UUID | None = None,
        search: str | None = None,
        outstanding_amount_min: float | None = None,
        outstanding_amount_max: float | None = None,
        opened_at_from: date | None = None,
        opened_at_to: date | None = None,
        created_at_from: date | None = None,
        created_at_to: date | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[CollectionCase], int]:
        """List all active collection cases (status != CLOSED)."""
        query = (
            select(CollectionCase)
            .options(
                joinedload(CollectionCase.invoice),
                joinedload(CollectionCase.customer),
                joinedload(CollectionCase.assigned_associate),
            )
            .where(
                CollectionCase.status != "CLOSED", CollectionCase.is_deleted.is_(False)
            )
        )
        query = self._apply_list_filters(
            query,
            status=status,
            priority=priority,
            aging_bucket=aging_bucket,
            customer_id=customer_id,
            assigned_to=assigned_to,
            search=search,
            outstanding_amount_min=outstanding_amount_min,
            outstanding_amount_max=outstanding_amount_max,
            opened_at_from=opened_at_from,
            opened_at_to=opened_at_to,
            created_at_from=created_at_from,
            created_at_to=created_at_to,
        )
        return await self._run_list_query(
            query, sort_by=sort_by, sort_order=sort_order, limit=limit, offset=offset
        )

    async def list_all(
        self,
        *,
        status: str | None = None,
        priority: str | None = None,
        aging_bucket: str | None = None,
        customer_id: UUID | None = None,
        assigned_to: UUID | None = None,
        search: str | None = None,
        outstanding_amount_min: float | None = None,
        outstanding_amount_max: float | None = None,
        opened_at_from: date | None = None,
        opened_at_to: date | None = None,
        created_at_from: date | None = None,
        created_at_to: date | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[CollectionCase], int]:
        """List all collection cases (including closed)."""
        query = (
            select(CollectionCase)
            .options(
                joinedload(CollectionCase.invoice),
                joinedload(CollectionCase.customer),
                joinedload(CollectionCase.assigned_associate),
            )
            .where(CollectionCase.is_deleted.is_(False))
        )
        query = self._apply_list_filters(
            query,
            status=status,
            priority=priority,
            aging_bucket=aging_bucket,
            customer_id=customer_id,
            assigned_to=assigned_to,
            search=search,
            outstanding_amount_min=outstanding_amount_min,
            outstanding_amount_max=outstanding_amount_max,
            opened_at_from=opened_at_from,
            opened_at_to=opened_at_to,
            created_at_from=created_at_from,
            created_at_to=created_at_to,
        )
        return await self._run_list_query(
            query, sort_by=sort_by, sort_order=sort_order, limit=limit, offset=offset
        )

    async def list_by_assigned_associate(
        self,
        associate_id: UUID,
        *,
        status: str | None = None,
        priority: str | None = None,
        aging_bucket: str | None = None,
        customer_id: UUID | None = None,
        search: str | None = None,
        outstanding_amount_min: float | None = None,
        outstanding_amount_max: float | None = None,
        opened_at_from: date | None = None,
        opened_at_to: date | None = None,
        created_at_from: date | None = None,
        created_at_to: date | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[CollectionCase], int]:
        """List active collection cases assigned to a specific associate."""
        query = (
            select(CollectionCase)
            .options(
                joinedload(CollectionCase.invoice),
                joinedload(CollectionCase.customer),
            )
            .where(
                CollectionCase.assigned_to == associate_id,
                CollectionCase.status != "CLOSED",
                CollectionCase.is_deleted.is_(False),
            )
        )
        query = self._apply_list_filters(
            query,
            status=status,
            priority=priority,
            aging_bucket=aging_bucket,
            customer_id=customer_id,
            search=search,
            outstanding_amount_min=outstanding_amount_min,
            outstanding_amount_max=outstanding_amount_max,
            opened_at_from=opened_at_from,
            opened_at_to=opened_at_to,
            created_at_from=created_at_from,
            created_at_to=created_at_to,
        )
        return await self._run_list_query(
            query, sort_by=sort_by, sort_order=sort_order, limit=limit, offset=offset
        )

    async def count_active_cases_for_associate(self, associate_id: UUID) -> int:
        """Count active collection cases assigned to a specific associate."""
        result = await self.db.execute(
            select(func.count(CollectionCase.id)).where(
                CollectionCase.assigned_to == associate_id,
                CollectionCase.status != "CLOSED",
                CollectionCase.is_deleted.is_(False),
            )
        )
        return result.scalar() or 0

    async def list_by_manager(
        self, manager_id: UUID, limit: int = 100, offset: int = 0
    ) -> list[CollectionCase]:
        """List active collection cases for a manager or escalated to a manager."""
        result = await self.db.execute(
            select(CollectionCase)
            .options(
                joinedload(CollectionCase.invoice),
                joinedload(CollectionCase.customer),
                joinedload(CollectionCase.assigned_associate),
            )
            .where(
                and_(
                    CollectionCase.status != "CLOSED",
                    CollectionCase.is_deleted.is_(False),
                    (CollectionCase.manager_id == manager_id)
                    | (CollectionCase.escalated_to_manager_id == manager_id),
                )
            )
            .order_by(CollectionCase.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def list_escalated(
        self,
        *,
        priority: str | None = None,
        aging_bucket: str | None = None,
        customer_id: UUID | None = None,
        assigned_to: UUID | None = None,
        search: str | None = None,
        outstanding_amount_min: float | None = None,
        outstanding_amount_max: float | None = None,
        opened_at_from: date | None = None,
        opened_at_to: date | None = None,
        created_at_from: date | None = None,
        created_at_to: date | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[CollectionCase], int]:
        """List all escalated collection cases."""
        query = (
            select(CollectionCase)
            .options(
                joinedload(CollectionCase.invoice),
                joinedload(CollectionCase.customer),
                joinedload(CollectionCase.assigned_associate),
            )
            .where(
                CollectionCase.status == "ESCALATED",
                CollectionCase.is_deleted.is_(False),
            )
        )
        query = self._apply_list_filters(
            query,
            priority=priority,
            aging_bucket=aging_bucket,
            customer_id=customer_id,
            assigned_to=assigned_to,
            search=search,
            outstanding_amount_min=outstanding_amount_min,
            outstanding_amount_max=outstanding_amount_max,
            opened_at_from=opened_at_from,
            opened_at_to=opened_at_to,
            created_at_from=created_at_from,
            created_at_to=created_at_to,
        )
        return await self._run_list_query(
            query, sort_by=sort_by, sort_order=sort_order, limit=limit, offset=offset
        )

    async def list_broken_promises(
        self,
        *,
        priority: str | None = None,
        aging_bucket: str | None = None,
        customer_id: UUID | None = None,
        assigned_to: UUID | None = None,
        search: str | None = None,
        outstanding_amount_min: float | None = None,
        outstanding_amount_max: float | None = None,
        opened_at_from: date | None = None,
        opened_at_to: date | None = None,
        created_at_from: date | None = None,
        created_at_to: date | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[CollectionCase], int]:
        """List collection cases that have an active broken promise."""
        query = (
            select(CollectionCase)
            .options(
                joinedload(CollectionCase.invoice),
                joinedload(CollectionCase.customer),
                joinedload(CollectionCase.assigned_associate),
            )
            .join(
                PaymentPromise, PaymentPromise.collection_case_id == CollectionCase.id
            )
            .where(
                PaymentPromise.status == "BROKEN",
                PaymentPromise.is_deleted.is_(False),
                CollectionCase.status != "CLOSED",
                CollectionCase.is_deleted.is_(False),
            )
            .distinct()
        )
        query = self._apply_list_filters(
            query,
            priority=priority,
            aging_bucket=aging_bucket,
            customer_id=customer_id,
            assigned_to=assigned_to,
            search=search,
            outstanding_amount_min=outstanding_amount_min,
            outstanding_amount_max=outstanding_amount_max,
            opened_at_from=opened_at_from,
            opened_at_to=opened_at_to,
            created_at_from=created_at_from,
            created_at_to=created_at_to,
        )
        return await self._run_list_query(
            query, sort_by=sort_by, sort_order=sort_order, limit=limit, offset=offset
        )

    async def list_open_or_in_progress(self) -> list[CollectionCase]:
        """Lists collection cases in OPEN or IN_PROGRESS status."""
        result = await self.db.execute(
            select(CollectionCase).where(
                CollectionCase.status.in_(["OPEN", "IN_PROGRESS"]),
                CollectionCase.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())

    async def list_non_closed_with_invoice(self) -> list[CollectionCase]:
        """Lists non-closed collection cases with invoice data loaded."""
        result = await self.db.execute(
            select(CollectionCase)
            .options(joinedload(CollectionCase.invoice))
            .where(
                CollectionCase.status != "CLOSED",
                CollectionCase.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())

    async def list_for_reminder_generation(self) -> list[CollectionCase]:
        """Lists collection cases eligible for reminder generation."""
        result = await self.db.execute(
            select(CollectionCase).where(
                CollectionCase.status.in_(["OPEN", "IN_PROGRESS", "ESCALATED"]),
                CollectionCase.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())

    async def get_aging_summary(self) -> dict[str, float]:
        """Sum outstanding amounts for open collection cases grouped by aging bucket."""
        summary = {
            "CURRENT": 0.0,
            "0-30": 0.0,
            "31-60": 0.0,
            "61-90": 0.0,
            "90_PLUS": 0.0,
        }

        case_query = (
            select(
                CollectionCase.aging_bucket,
                func.sum(CollectionCase.outstanding_amount_snapshot),
            )
            .where(
                CollectionCase.status != "CLOSED",
                CollectionCase.is_deleted.is_(False),
            )
            .group_by(CollectionCase.aging_bucket)
        )
        case_result = await self.db.execute(case_query)
        for bucket, amt in case_result.all():
            if bucket in summary:
                summary[bucket] = float(amt or 0.0)
        return summary

    async def get_analytics_metrics(self) -> dict[str, Any]:
        """Compute metrics for the collections module dashboards."""
        # Open Cases count (OPEN, IN_PROGRESS, PROMISED, ESCALATED, DISPUTED)
        res_open = await self.db.execute(
            select(func.count(CollectionCase.id)).where(
                CollectionCase.status != "CLOSED",
                CollectionCase.is_deleted.is_(False),
            )
        )
        open_count = res_open.scalar() or 0

        # Escalated Cases count
        res_esc = await self.db.execute(
            select(func.count(CollectionCase.id)).where(
                CollectionCase.status == "ESCALATED",
                CollectionCase.is_deleted.is_(False),
            )
        )
        esc_count = res_esc.scalar() or 0

        # Broken Promises count — match list_broken_promises: distinct
        # non-closed cases that have at least one broken promise.
        res_broken = await self.db.execute(
            select(func.count(func.distinct(CollectionCase.id)))
            .join(
                PaymentPromise,
                PaymentPromise.collection_case_id == CollectionCase.id,
            )
            .where(
                PaymentPromise.status == "BROKEN",
                PaymentPromise.is_deleted.is_(False),
                CollectionCase.status != "CLOSED",
                CollectionCase.is_deleted.is_(False),
            )
        )
        broken_count = res_broken.scalar() or 0

        # Total outstanding contacted & current outstanding
        query_amounts = (
            select(
                func.sum(CollectionCase.outstanding_amount_snapshot),
                func.sum(Invoice.outstanding_amount),
            )
            .join(Invoice, Invoice.id == CollectionCase.invoice_id)
            .where(CollectionCase.is_deleted.is_(False))
        )
        res_amounts = await self.db.execute(query_amounts)
        row = res_amounts.first()
        snapshot_sum = float(row[0] or 0.0) if row else 0.0
        current_sum = float(row[1] or 0.0) if row else 0.0

        collected_amount = max(0.0, snapshot_sum - current_sum)
        effectiveness = (collected_amount / snapshot_sum) if snapshot_sum > 0 else 0.0

        return {
            "open_cases": open_count,
            "escalated_cases": esc_count,
            "broken_promises": broken_count,
            "collected_amount": collected_amount,
            "collection_effectiveness": effectiveness,
        }
