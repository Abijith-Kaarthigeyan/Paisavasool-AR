from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from src.data.models.postgres.collection_case import CollectionCase
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.payment_promise import PaymentPromise
from src.data.repositories.session_mixin import SessionMixin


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

    async def list_all_active(
        self, limit: int = 100, offset: int = 0
    ) -> list[CollectionCase]:
        """List all active collection cases (status != CLOSED)."""
        result = await self.db.execute(
            select(CollectionCase)
            .options(
                joinedload(CollectionCase.invoice),
                joinedload(CollectionCase.customer),
                joinedload(CollectionCase.assigned_associate),
            )
            .where(
                CollectionCase.status != "CLOSED", CollectionCase.is_deleted.is_(False)
            )
            .order_by(CollectionCase.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def list_all(self, limit: int = 100, offset: int = 0) -> list[CollectionCase]:
        """List all collection cases (including closed)."""
        result = await self.db.execute(
            select(CollectionCase)
            .options(
                joinedload(CollectionCase.invoice),
                joinedload(CollectionCase.customer),
                joinedload(CollectionCase.assigned_associate),
            )
            .where(CollectionCase.is_deleted.is_(False))
            .order_by(CollectionCase.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def list_by_assigned_associate(
        self, associate_id: UUID, limit: int = 100, offset: int = 0
    ) -> list[CollectionCase]:
        """List active collection cases assigned to a specific associate."""
        result = await self.db.execute(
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
            .order_by(CollectionCase.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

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
        self, limit: int = 100, offset: int = 0
    ) -> list[CollectionCase]:
        """List all escalated collection cases."""
        result = await self.db.execute(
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
            .order_by(CollectionCase.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def list_broken_promises(
        self, limit: int = 100, offset: int = 0
    ) -> list[CollectionCase]:
        """List collection cases that have an active broken promise."""
        result = await self.db.execute(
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
            .order_by(CollectionCase.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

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
