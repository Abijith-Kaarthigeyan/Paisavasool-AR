from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends

from src.api.rest.collections_dependencies import (
    get_collection_activity_service,
    get_collection_analytics_service,
    get_collection_case_service,
    get_dispute_integration_service,
    get_escalation_service,
    get_payment_promise_service,
    get_reminder_service,
)
from src.core.security.dependencies import require_roles
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.collection_analytics_service import CollectionAnalyticsService
from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.dispute_integration import DisputeIntegrationService
from src.core.services.escalation_service import EscalationService
from src.core.services.payment_promise_service import PaymentPromiseService
from src.core.services.reminder_service import ReminderService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.collections import (
    AgingSummaryResponse,
    CollectionActivityCreate,
    CollectionActivityResponse,
    CollectionCaseDetailResponse,
    CollectionCaseResponse,
    OverrideStatusPayload,
    PaymentPromiseCreate,
    PaymentPromiseResponse,
    ReassignPayload,
    ReminderHistoryResponse,
)

router = APIRouter(prefix="/collections", tags=["Collections"])


@router.get("", response_model=list[CollectionCaseResponse])
async def get_collections(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
):
    """List collection cases according to role permissions."""
    return await case_service.list_cases_for_user(current_user.role, current_user.sub)


@router.get("/open", response_model=list[CollectionCaseResponse])
async def get_open_collections(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
):
    """List active collection cases."""
    return await case_service.list_open_cases_for_user(
        current_user.role, current_user.sub
    )


@router.get("/escalated", response_model=list[CollectionCaseResponse])
async def get_escalated_collections(
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_MANAGER])),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
):
    """List escalated cases (Managers only)."""
    return await case_service.list_escalated_cases()


@router.get("/assigned/me", response_model=list[CollectionCaseResponse])
async def get_my_collections(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_ASSOCIATE, RoleName.FINANCE_MANAGER])
    ),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
):
    """List cases assigned to the authenticated user."""
    return await case_service.list_assigned_cases(current_user.sub)


@router.get("/broken-promises", response_model=list[CollectionCaseResponse])
async def get_broken_promises(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
):
    """List cases with broken promises."""
    return await case_service.list_broken_promises()


@router.get("/aging-summary", response_model=AgingSummaryResponse)
async def get_collections_aging_summary(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    analytics_service: CollectionAnalyticsService = Depends(
        get_collection_analytics_service
    ),
):
    """Get aging buckets summary."""
    return await analytics_service.get_aging_summary()


@router.get("/{id}", response_model=CollectionCaseDetailResponse)
async def get_collection_by_id(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
):
    """Fetch collection case by ID with access verification."""
    case = await case_service.get_case_by_id(id)
    case_service.verify_associate_access(case, current_user.role, current_user.sub)
    return case


@router.post("/{id}/assign", response_model=CollectionCaseResponse)
async def assign_collection(
    id: UUID,
    payload: ReassignPayload,
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_MANAGER])),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
):
    """Assign collection case to an associate (Managers only)."""
    return await case_service.reassign_case(
        id, payload.new_associate_id, current_user.sub
    )


@router.post("/{id}/reassign", response_model=CollectionCaseResponse)
async def reassign_collection(
    id: UUID,
    payload: ReassignPayload,
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_MANAGER])),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
):
    """Reassign collection case to another associate (Managers only)."""
    return await case_service.reassign_case(
        id, payload.new_associate_id, current_user.sub
    )


@router.post("/{id}/activity", response_model=CollectionActivityResponse)
async def create_collection_activity(
    id: UUID,
    payload: CollectionActivityCreate,
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
    activity_service: CollectionActivityService = Depends(
        get_collection_activity_service
    ),
):
    """Add manual activity for a collection case."""
    case = await case_service.get_case_by_id(id)
    case_service.verify_associate_access(case, current_user.role, current_user.sub)

    return await activity_service.create_activity(
        collection_case_id=id,
        activity_type=payload.activity_type,
        notes=payload.notes,
        performed_by=current_user.sub,
    )


@router.post("/{id}/promise", response_model=PaymentPromiseResponse)
async def create_payment_promise(
    id: UUID,
    payload: PaymentPromiseCreate,
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
    promise_service: PaymentPromiseService = Depends(get_payment_promise_service),
):
    """Create a promise to pay commitment."""
    case = await case_service.get_case_by_id(id)
    case_service.verify_associate_access(case, current_user.role, current_user.sub)

    return await promise_service.create_promise(
        collection_case_id=id,
        promised_amount=payload.promised_amount,
        promised_date=payload.promised_date,
        today=datetime.now().date(),
        performed_by=current_user.sub,
    )


@router.post("/{id}/escalate", response_model=CollectionCaseResponse)
async def escalate_collection(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    escalation_service: EscalationService = Depends(get_escalation_service),
):
    """Manually trigger manager escalation for a collection case."""
    return await escalation_service.escalate_case(id, datetime.now())


@router.post("/{id}/close", response_model=CollectionCaseResponse)
async def close_collection(
    id: UUID,
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_MANAGER])),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
):
    """Close a collection case manually (Managers only)."""
    return await case_service.close_case(
        id, datetime.now(), reason="MANUAL", performed_by=current_user.sub
    )


@router.post("/{id}/override-status", response_model=CollectionCaseResponse)
async def override_collection_status(
    id: UUID,
    payload: OverrideStatusPayload,
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_MANAGER])),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
):
    """Override collection case status manually (Managers only)."""
    return await case_service.override_status(id, payload.new_status, current_user.sub)


@router.post("/invoices/{invoice_id}/dispute", response_model=CollectionCaseResponse)
async def flag_dispute_endpoint(
    invoice_id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    dispute_service: DisputeIntegrationService = Depends(
        get_dispute_integration_service
    ),
):
    """Flags an invoice as disputed, pausing collections activity."""
    return await dispute_service.flag_dispute(invoice_id, datetime.now())


@router.post("/invoices/{invoice_id}/resolve", response_model=CollectionCaseResponse)
async def resolve_dispute_endpoint(
    invoice_id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    dispute_service: DisputeIntegrationService = Depends(
        get_dispute_integration_service
    ),
):
    """Resolves a dispute on an invoice, resuming collections activity."""
    return await dispute_service.resolve_dispute(invoice_id, datetime.now())


router_promises = APIRouter(prefix="/promises", tags=["Promises"])


@router_promises.get("", response_model=list[PaymentPromiseResponse])
async def list_promises(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    promise_service: PaymentPromiseService = Depends(get_payment_promise_service),
):
    """List all payment promises."""
    return await promise_service.list_all_promises()


@router_promises.get("/{id}", response_model=PaymentPromiseResponse)
async def get_promise_by_id(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    promise_service: PaymentPromiseService = Depends(get_payment_promise_service),
):
    """Fetch payment promise details by ID."""
    return await promise_service.get_promise_by_id(id)


router_reminders = APIRouter(prefix="/reminders", tags=["Reminders"])


@router_reminders.get("/history", response_model=list[ReminderHistoryResponse])
async def list_reminders_history(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    reminder_service: ReminderService = Depends(get_reminder_service),
):
    """List all sent and pending reminders history."""
    return await reminder_service.list_reminder_history()
