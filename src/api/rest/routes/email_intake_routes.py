from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from src.api.rest.dependencies import get_email_intake_service
from src.core.security.dependencies import require_roles
from src.core.services.email_intake_service import EmailIntakeService
from src.observability.metrics import metrics_manager
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.email_intake import (
    EmailIntakeDetailsResponse,
    EmailIntakeManualActionRequest,
    EmailPollResponse,
)

router = APIRouter(prefix="/emails", tags=["Email Intake Management"])


@router.get("/manual-review", response_model=list[EmailIntakeDetailsResponse])
async def list_manual_review_emails(
    response: Response,
    limit: int = 100,
    offset: int = 0,
    search: str | None = Query(
        None, description="Search by customer email or email subject"
    ),
    classification: str | None = Query(
        None, description="Filter by classification result"
    ),
    created_at_from: datetime | None = Query(
        None, description="Created-at range start"
    ),
    created_at_to: datetime | None = Query(None, description="Created-at range end"),
    sort_by: str | None = Query(
        None,
        description=(
            "Allowlisted sort column: created_at, customer_email, classification, "
            "confidence"
        ),
    ),
    sort_order: str | None = Query(
        "desc", description="Sort direction: asc or desc (default desc)"
    ),
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_ASSOCIATE])),
    email_intake_service: EmailIntakeService = Depends(get_email_intake_service),
) -> list[EmailIntakeDetailsResponse]:
    """Retrieves all email intake records currently in MANUAL_REVIEW status.

    Only accessible by FINANCE_ASSOCIATE role.
    """
    items, total = await email_intake_service.list_manual_review(
        search=search,
        classification=classification,
        created_at_from=created_at_from,
        created_at_to=created_at_to,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )
    response.headers["X-Total-Count"] = str(total)
    return [EmailIntakeDetailsResponse.model_validate(item) for item in items]


@router.post("/poll", response_model=EmailPollResponse)
async def poll_inbox(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_ASSOCIATE, RoleName.FINANCE_MANAGER])
    ),
    email_intake_service: EmailIntakeService = Depends(get_email_intake_service),
) -> EmailPollResponse:
    """Manually poll Gmail for unread emails and process them."""
    counts = await email_intake_service.process_unread_emails()
    return EmailPollResponse.model_validate(counts)


@router.post("/{intake_id}/confirm", response_model=EmailIntakeDetailsResponse)
async def confirm_email_manual_action(
    intake_id: UUID,
    body: EmailIntakeManualActionRequest,
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_ASSOCIATE])),
    email_intake_service: EmailIntakeService = Depends(get_email_intake_service),
) -> EmailIntakeDetailsResponse:
    """Confirms a manual review action (route or dismiss) on a queued email intake."""
    intake = await email_intake_service.confirm_manual_action(
        intake_id, body, user_id=current_user.sub
    )
    return EmailIntakeDetailsResponse.model_validate(intake)


@router.get("/metrics")
async def get_email_intake_metrics() -> dict[str, int]:
    """Retrieves the current email intake and routing metrics."""
    return metrics_manager.get_all_metrics()
