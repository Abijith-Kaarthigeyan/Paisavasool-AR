import random
from datetime import date, datetime
from uuid import UUID

from src.core.exceptions.business_exceptions import (
    CollectionCaseAlreadyExistsException,
    CollectionCaseNotFoundException,
    ForbiddenException,
    ValidationException,
)
from src.core.services.aging_calculation_service import AgingCalculationService
from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.reminder_service import ReminderService
from src.data.models.postgres.collection_case import CollectionCase
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.user_repository import UserRepository
from src.schemas.auth import RoleName


class CollectionCaseService:
    """Service to manage collection case lifecycle."""

    def __init__(
        self,
        case_repo: CollectionCaseRepository,
        user_repo: UserRepository,
        activity_service: CollectionActivityService,
        reminder_service: ReminderService,
        audit_service: AuditService,
    ):
        self.case_repo = case_repo
        self.user_repo = user_repo
        self.activity_service = activity_service
        self.reminder_service = reminder_service
        self.audit_service = audit_service

    async def get_case_by_id(self, case_id: UUID) -> CollectionCase:
        """Fetch collection case by ID."""
        case = await self.case_repo.get_by_id(case_id)
        if not case:
            raise CollectionCaseNotFoundException(
                f"Collection case {case_id} not found."
            )
        return case

    def verify_associate_access(
        self, case: CollectionCase, role: RoleName, user_id: UUID
    ) -> None:
        """Ensure a finance associate may access the given case."""
        if role == RoleName.FINANCE_ASSOCIATE and case.assigned_to != user_id:
            raise ForbiddenException("Access to this collection case is denied.")

    async def list_cases_for_user(
        self,
        role: RoleName,
        user_id: UUID,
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
        if role == RoleName.FINANCE_ASSOCIATE:
            return await self.case_repo.list_by_assigned_associate(
                user_id,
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
                sort_by=sort_by,
                sort_order=sort_order,
                limit=limit,
                offset=offset,
            )
        return await self.case_repo.list_all(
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
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
            offset=offset,
        )

    async def list_open_cases_for_user(
        self,
        role: RoleName,
        user_id: UUID,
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
        if role == RoleName.FINANCE_ASSOCIATE:
            return await self.case_repo.list_by_assigned_associate(
                user_id,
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
                sort_by=sort_by,
                sort_order=sort_order,
                limit=limit,
                offset=offset,
            )
        return await self.case_repo.list_all_active(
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
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
            offset=offset,
        )

    async def list_escalated_cases(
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
        return await self.case_repo.list_escalated(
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
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
            offset=offset,
        )

    async def list_assigned_cases(
        self,
        user_id: UUID,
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
        return await self.case_repo.list_by_assigned_associate(
            user_id,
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
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
            offset=offset,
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
        return await self.case_repo.list_broken_promises(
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
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
            offset=offset,
        )

    async def ensure_case_for_overdue_invoice(
        self,
        *,
        invoice_id: UUID,
        customer_id: UUID,
        due_date: date,
        outstanding_amount: float,
        today: date | None = None,
    ) -> CollectionCase | None:
        """Create a collection case when an invoice is overdue and has no active case.

        Idempotent: returns the existing active case when present. Returns None when
        the invoice is still CURRENT or has no outstanding balance. Safe to call from
        invoice upload; the daily aging scheduler remains the backfill path.

        Args:
            invoice_id: Invoice to evaluate.
            customer_id: Customer owning the invoice.
            due_date: Invoice due date used for aging.
            outstanding_amount: Current outstanding balance.
            today: Evaluation date (defaults to ``date.today()``).

        Returns:
            The created or existing active case, or None if not eligible.
        """
        if outstanding_amount <= 0:
            return None

        evaluation_date = today or date.today()
        bucket = AgingCalculationService.calculate_bucket(due_date, evaluation_date)
        if bucket == "CURRENT":
            return None

        existing = await self.case_repo.get_active_by_invoice_id(invoice_id)
        if existing:
            return existing

        priority = AgingCalculationService.calculate_priority(bucket)
        return await self.create_case(
            invoice_id=invoice_id,
            customer_id=customer_id,
            outstanding_amount_snapshot=float(outstanding_amount),
            aging_bucket=bucket,
            priority=priority,
        )

    async def create_case(
        self,
        *,
        invoice_id: UUID,
        customer_id: UUID,
        outstanding_amount_snapshot: float,
        aging_bucket: str,
        priority: str,
    ) -> CollectionCase:
        """Create a new collection case with automatic assignment.

        Args:
            invoice_id: Mapped invoice ID.
            customer_id: Mapped customer ID.
            outstanding_amount_snapshot: Snapshot of amount outstanding.
            aging_bucket: Initial aging bucket.
            priority: Calculated priority.

        Returns:
            The created CollectionCase.
        """
        # Validate that no active case exists for this invoice
        existing = await self.case_repo.get_active_by_invoice_id(invoice_id)
        if existing:
            raise CollectionCaseAlreadyExistsException(
                f"An active collection case already exists for invoice {invoice_id}."
            )

        # 1. Fetch all ACTIVE Finance Associates
        associates = await self.user_repo.get_active_finance_associates()
        assigned_to = None
        manager_id = None

        if associates:
            # 2. Calculate active case count for each associate
            counts = []
            for associate in associates:
                count = await self.case_repo.count_active_cases_for_associate(
                    associate.id
                )
                counts.append((associate, count))

            # 3. Determine the lowest active case count
            min_count = min(cnt for _, cnt in counts)

            # 4. Filter associates with the lowest count
            filtered_associates = [assoc for assoc, cnt in counts if cnt == min_count]

            # 5. Randomly select one associate
            selected = random.choice(filtered_associates)
            assigned_to = selected.id
            manager_id = selected.manager_id

        # 6. Create Case with status = OPEN
        case = await self.case_repo.create_collection_case(
            invoice_id=invoice_id,
            customer_id=customer_id,
            outstanding_amount_snapshot=outstanding_amount_snapshot,
            aging_bucket=aging_bucket,
            priority=priority,
            status="OPEN",
            assigned_to=assigned_to,
            manager_id=manager_id,
        )

        # Log CASE_CREATED audit event
        await self.audit_service.log_event(
            action="CASE_CREATED",
            entity_type="CollectionCase",
            entity_id=case.id,
            user_id=UUID("00000000-0000-0000-0000-000000000001"),
            metadata={"assigned_to": str(assigned_to) if assigned_to else None},
        )

        # If assigned, log CASE_ASSIGNED activity and audit event
        if assigned_to:
            await self.activity_service.create_activity(
                collection_case_id=case.id,
                activity_type="CASE_ASSIGNED",
                notes=f"Collection case automatically assigned to associate (ID: {assigned_to}).",
            )
            await self.audit_service.log_event(
                action="CASE_ASSIGNED",
                entity_type="CollectionCase",
                entity_id=case.id,
                user_id=UUID("00000000-0000-0000-0000-000000000001"),
                metadata={"assigned_to": str(assigned_to)},
            )

        return case

    async def close_case(
        self,
        case_id: UUID,
        current_datetime: datetime,
        reason: str = "MANUAL",
        performed_by: UUID | None = None,
    ) -> CollectionCase:
        """Close a collection case (idempotent).

        Args:
            case_id: The collection case ID.
            current_datetime: Closure timestamp.
            reason: Reason for closure ("PAYMENT", "MANUAL", "CANCELLED").
            performed_by: User ID of the performer.

        Returns:
            The closed CollectionCase.
        """
        case = await self.case_repo.get_by_id(case_id)
        if not case:
            raise CollectionCaseNotFoundException(
                f"Collection case {case_id} not found."
            )

        # Idempotency check:
        if case.status == "CLOSED":
            return case

        # Close collection case
        case.status = "CLOSED"
        case.closed_at = current_datetime
        await self.case_repo.update_collection_case(case)

        # Cancel all pending reminders
        await self.reminder_service.cancel_pending_reminders(case.id)

        # If reason is PAYMENT, log PAYMENT_RECEIVED
        user_uuid = performed_by or UUID("00000000-0000-0000-0000-000000000001")
        if reason == "PAYMENT":
            await self.activity_service.create_activity(
                collection_case_id=case.id,
                activity_type="PAYMENT_RECEIVED",
                notes="Outstanding balance settled by payment.",
                performed_by=performed_by,
            )
            await self.audit_service.log_event(
                action="PAYMENT_RECEIVED",
                entity_type="CollectionCase",
                entity_id=case.id,
                user_id=user_uuid,
            )

        # Create CASE_CLOSED activity and audit events
        await self.activity_service.create_activity(
            collection_case_id=case.id,
            activity_type="CASE_CLOSED",
            notes=f"Collection case closed. Reason: {reason}.",
            performed_by=performed_by,
        )
        await self.audit_service.log_event(
            action="CASE_CLOSED",
            entity_type="CollectionCase",
            entity_id=case.id,
            user_id=user_uuid,
            metadata={"reason": reason},
        )

        return case

    async def reassign_case(
        self,
        case_id: UUID,
        new_associate_id: UUID,
        performed_by: UUID,
    ) -> CollectionCase:
        """Manually reassign a collection case to another associate (Finance Manager action).

        Args:
            case_id: The collection case ID.
            new_associate_id: Target associate's User ID.
            performed_by: Reassigning Manager's User ID.

        Returns:
            The reassigned CollectionCase.
        """
        case = await self.get_case_by_id(case_id)
        new_associate = await self.user_repo.get_user_by_id(new_associate_id)
        if not new_associate:
            raise ValidationException("New associate user not found.")

        # Update assignment
        case.assigned_to = new_associate_id
        case.manager_id = new_associate.manager_id
        await self.case_repo.update_collection_case(case)

        # Create Collection Activity & Audit Event
        await self.activity_service.create_activity(
            collection_case_id=case.id,
            activity_type="CASE_ASSIGNED",
            notes=f"Collection case manually reassigned to associate {new_associate.email}.",
            performed_by=performed_by,
        )

        await self.audit_service.log_event(
            action="CASE_ASSIGNED",
            entity_type="CollectionCase",
            entity_id=case.id,
            user_id=performed_by,
            metadata={"assigned_to": str(new_associate_id), "type": "reassign"},
        )

        return case

    async def override_status(
        self,
        case_id: UUID,
        new_status: str,
        performed_by: UUID,
    ) -> CollectionCase:
        """Override collection status (Finance Manager action).

        Args:
            case_id: The collection case ID.
            new_status: The target override status.
            performed_by: Override performer ID.

        Returns:
            The updated CollectionCase.
        """
        case = await self.get_case_by_id(case_id)
        allowed_statuses = {
            "OPEN",
            "IN_PROGRESS",
            "PROMISED",
            "ESCALATED",
            "DISPUTED",
            "CLOSED",
        }
        if new_status not in allowed_statuses:
            raise ValidationException(
                f"Invalid collection status override: {new_status}"
            )

        old_status = case.status
        if old_status == new_status:
            return case

        # Apply status override
        case.status = new_status
        if new_status == "CLOSED":
            case.closed_at = datetime.now()
            await self.reminder_service.cancel_pending_reminders(case.id)
            # Create closure activity/audit
            await self.activity_service.create_activity(
                collection_case_id=case.id,
                activity_type="CASE_CLOSED",
                notes="Collection case manually closed via status override.",
                performed_by=performed_by,
            )
            await self.audit_service.log_event(
                action="CASE_CLOSED",
                entity_type="CollectionCase",
                entity_id=case.id,
                user_id=performed_by,
                metadata={"reason": "override"},
            )
        elif new_status == "ESCALATED":
            # Populate escalated fields
            case.escalated_at = datetime.now()
            case.escalated_to_manager_id = case.manager_id or performed_by
            await self.activity_service.create_activity(
                collection_case_id=case.id,
                activity_type="ESCALATED",
                notes="Collection case escalated via status override.",
                performed_by=performed_by,
            )
            await self.audit_service.log_event(
                action="ESCALATED",
                entity_type="CollectionCase",
                entity_id=case.id,
                user_id=performed_by,
                metadata={"escalated_to_manager_id": str(case.escalated_to_manager_id)},
            )
        else:
            # Create a general follow-up activity
            await self.activity_service.create_activity(
                collection_case_id=case.id,
                activity_type="FOLLOW_UP",
                notes=f"Status manually overridden from {old_status} to {new_status}.",
                performed_by=performed_by,
            )

        await self.case_repo.update_collection_case(case)
        return case
