from fastapi import APIRouter, Depends

from src.api.rest.dependencies import get_email_intake_service
from src.core.security.dependencies import require_roles
from src.core.services.email_intake_service import EmailIntakeService
from src.observability.metrics import metrics_manager
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.email_intake import EmailIntakeDetailsResponse

router = APIRouter(prefix="/emails", tags=["Email Intake Management"])


@router.get("/manual-review", response_model=list[EmailIntakeDetailsResponse])
async def list_manual_review_emails(
    limit: int = 100,
    offset: int = 0,
    current_user: TokenPayload = Depends(
        require_roles([RoleName.ADMIN, RoleName.FINANCE_MANAGER])
    ),
    email_intake_service: EmailIntakeService = Depends(get_email_intake_service),
) -> list[EmailIntakeDetailsResponse]:
    """Retrieves all email intake records currently in MANUAL_REVIEW status.

    Only accessible by ADMIN and FINANCE_MANAGER roles.
    """
    items = await email_intake_service.list_manual_review(limit=limit, offset=offset)
    return [EmailIntakeDetailsResponse.model_validate(item) for item in items]


@router.get("/metrics")
async def get_email_intake_metrics() -> dict[str, int]:
    """Retrieves the current email intake and routing metrics."""
    return metrics_manager.get_all_metrics()


@router.post("/poll")
async def trigger_email_polling(
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    email_intake_service: EmailIntakeService = Depends(get_email_intake_service),
) -> dict[str, str]:
    """Manually triggers Gmail polling, email classification, and routing workflow.

    Accessible by finance users from the dashboard poll button.
    """
    await email_intake_service.process_unread_emails()
    return {"status": "SUCCESS", "message": "Email intake polling executed."}
