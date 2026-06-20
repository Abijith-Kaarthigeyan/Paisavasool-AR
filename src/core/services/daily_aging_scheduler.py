from datetime import date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from src.core.services.aging_calculation_service import AgingCalculationService
from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.escalation_service import EscalationService
from src.core.services.reminder_service import ReminderService
from src.data.models.postgres.collection_case import CollectionCase
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.payment_promise import PaymentPromise
from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.payment_promise_repository import PaymentPromiseRepository
from src.observability.logging.logger import logger


class DailyAgingScheduler:
    """Scheduler Service for calculations, checks, reminders, and escalations."""

    def __init__(
        self,
        db: AsyncSession,
        case_repo: CollectionCaseRepository,
        promise_repo: PaymentPromiseRepository,
        snapshot_repo: AgingSnapshotRepository,
        case_service: CollectionCaseService,
        activity_service: CollectionActivityService,
        reminder_service: ReminderService,
        escalation_service: EscalationService,
        audit_service: AuditService,
    ):
        self.db = db
        self.case_repo = case_repo
        self.promise_repo = promise_repo
        self.snapshot_repo = snapshot_repo
        self.case_service = case_service
        self.activity_service = activity_service
        self.reminder_service = reminder_service
        self.escalation_service = escalation_service
        self.audit_service = audit_service

    async def run_daily_aging(self, today: date) -> int:
        """Fetch open invoices, calculate aging, write snapshots, and update/create cases.

        Args:
            today: Date of execution.

        Returns:
            Number of invoices processed.
        """
        # Fetch open invoices (status = PENDING or PARTIALLY_PAID)
        query = select(Invoice).where(
            Invoice.status.in_(["PENDING", "PARTIALLY_PAID"]),
            Invoice.is_deleted.is_(False),
        )
        result = await self.db.execute(query)
        invoices = result.scalars().all()

        processed_count = 0

        for invoice in invoices:
            # 1. Calculate invoice aging bucket
            bucket = AgingCalculationService.calculate_bucket(invoice.due_date, today)

            # 2. Create or update aging snapshot
            await self.snapshot_repo.create_or_update_snapshot(
                snapshot_date=today,
                customer_id=invoice.customer_id,
                invoice_id=invoice.id,
                outstanding_amount=float(invoice.outstanding_amount),
                aging_bucket=bucket,
            )

            # 3. Check for existing active collection case
            case = await self.case_repo.get_active_by_invoice_id(invoice.id)

            if bucket != "CURRENT":
                priority = AgingCalculationService.calculate_priority(bucket)

                if not case:
                    # Create a new collection case
                    await self.case_service.create_case(
                        invoice_id=invoice.id,
                        customer_id=invoice.customer_id,
                        outstanding_amount_snapshot=float(invoice.outstanding_amount),
                        aging_bucket=bucket,
                        priority=priority,
                    )
                else:
                    # Update existing collection case outstanding amount snapshot
                    case.outstanding_amount_snapshot = float(invoice.outstanding_amount)

                    # If aging bucket transitions:
                    if case.aging_bucket != bucket:
                        old_bucket = case.aging_bucket
                        case.aging_bucket = bucket
                        case.priority = priority
                        await self.case_repo.update_collection_case(case)

                        # Log AGING_BUCKET_CHANGED activity & audit
                        await self.activity_service.create_activity(
                            collection_case_id=case.id,
                            activity_type="AGING_BUCKET_CHANGED",
                            notes=f"Aging bucket changed from {old_bucket} to {bucket}.",
                        )
                        await self.audit_service.log_event(
                            action="AGING_BUCKET_CHANGED",
                            entity_type="CollectionCase",
                            entity_id=case.id,
                            user_id=UUID("00000000-0000-0000-0000-000000000001"),
                            metadata={"old_bucket": old_bucket, "new_bucket": bucket},
                        )
            else:
                # If invoice becomes CURRENT (which is unusual for existing overdue cases,
                # but if outstanding amount changes or status requires close, let's keep case as is or close if paid)
                if case:
                    case.outstanding_amount_snapshot = float(invoice.outstanding_amount)
                    await self.case_repo.update_collection_case(case)

            processed_count += 1

        return processed_count

    async def monitor_collection_cases(self, today: date) -> dict[str, int]:
        """Verify active promises, escalate cases, and auto-close paid collection cases.

        Args:
            today: Date of execution.

        Returns:
            Dict containing counts of actions taken.
        """
        results = {
            "promises_fulfilled": 0,
            "promises_broken": 0,
            "escalations": 0,
            "cases_closed": 0,
        }

        # 1. Check active promises
        promises_query = select(PaymentPromise).where(
            PaymentPromise.status == "ACTIVE",
            PaymentPromise.is_deleted.is_(False),
        )
        promises_res = await self.db.execute(promises_query)
        active_promises = promises_res.scalars().all()

        for promise in active_promises:
            case = await self.case_repo.get_by_id(promise.collection_case_id)
            if not case:
                continue

            outstanding = float(case.invoice.outstanding_amount)
            # If outstanding is 0, promise is FULFILLED
            if outstanding <= 0:
                promise.status = "FULFILLED"
                await self.promise_repo.update_promise(promise)

                # Log activity & audit
                await self.activity_service.create_activity(
                    collection_case_id=case.id,
                    activity_type="PROMISE_FULFILLED",
                    notes="Promise fulfilled successfully.",
                )
                await self.audit_service.log_event(
                    action="PROMISE_FULFILLED",
                    entity_type="CollectionCase",
                    entity_id=case.id,
                    user_id=UUID("00000000-0000-0000-0000-000000000001"),
                    metadata={"promise_id": str(promise.id)},
                )
                results["promises_fulfilled"] += 1

            # If promised date has passed and outstanding exists, promise is BROKEN
            elif today > promise.promised_date:
                promise.status = "BROKEN"
                await self.promise_repo.update_promise(promise)

                # Log activity & audit
                await self.activity_service.create_activity(
                    collection_case_id=case.id,
                    activity_type="PROMISE_BROKEN",
                    notes="Promise to pay was broken.",
                )
                await self.audit_service.log_event(
                    action="PROMISE_BROKEN",
                    entity_type="CollectionCase",
                    entity_id=case.id,
                    user_id=UUID("00000000-0000-0000-0000-000000000001"),
                    metadata={"promise_id": str(promise.id)},
                )
                results["promises_broken"] += 1

                # Escalation Rules: Broken Promises trigger auto-escalation
                try:
                    await self.escalation_service.escalate_case(case.id, datetime.now())
                    results["escalations"] += 1
                except Exception as e:
                    logger.error(
                        f"Failed to automatically escalate case {case.id} after broken promise: {e}"
                    )

        # 2. Escalation check: Auto escalate 90_PLUS aging bucket invoices
        open_cases_query = select(CollectionCase).where(
            CollectionCase.status.in_(["OPEN", "IN_PROGRESS"]),
            CollectionCase.is_deleted.is_(False),
        )
        open_cases_res = await self.db.execute(open_cases_query)
        open_cases = open_cases_res.scalars().all()

        for case in open_cases:
            if case.aging_bucket == "90_PLUS":
                try:
                    await self.escalation_service.escalate_case(case.id, datetime.now())
                    results["escalations"] += 1
                except Exception as e:
                    logger.error(
                        f"Failed to automatically escalate 90_PLUS case {case.id}: {e}"
                    )

        # 3. Close paid collection cases (Invoice status paid/cancelled)
        active_cases_query = (
            select(CollectionCase)
            .options(joinedload(CollectionCase.invoice))
            .where(
                CollectionCase.status != "CLOSED",
                CollectionCase.is_deleted.is_(False),
            )
        )
        active_cases_res = await self.db.execute(active_cases_query)
        active_cases = active_cases_res.scalars().all()

        for case in active_cases:
            inv = case.invoice
            if inv.status in ("PAID", "CANCELLED"):
                reason = "PAYMENT" if inv.status == "PAID" else "CANCELLED"
                await self.case_service.close_case(
                    case_id=case.id,
                    current_datetime=datetime.now(),
                    reason=reason,
                )
                results["cases_closed"] += 1

        return results

    async def generate_reminders(self, current_datetime: datetime) -> int:
        """Trigger reminder evaluation and generation for all active cases.

        Args:
            current_datetime: Scheduled execution datetime.

        Returns:
            Number of reminders created.
        """
        # Fetch all open/in progress/escalated collection cases
        query = select(CollectionCase).where(
            CollectionCase.status.in_(["OPEN", "IN_PROGRESS", "ESCALATED"]),
            CollectionCase.is_deleted.is_(False),
        )
        result = await self.db.execute(query)
        cases = result.scalars().all()

        created_count = 0
        for case in cases:
            try:
                reminder = await self.reminder_service.generate_reminder(
                    case.id, current_datetime
                )
                if reminder:
                    created_count += 1
            except Exception as e:
                logger.error(
                    f"Failed to evaluate/generate reminder for case {case.id}: {e}"
                )

        return created_count
