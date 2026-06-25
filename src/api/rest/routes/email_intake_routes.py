from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.security.dependencies import require_roles
from src.core.services.email_intake_service import EmailIntakeService
from src.data.clients.postgres_client import get_async_db
from src.data.repositories.email_intake_repository import EmailIntakeRepository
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
    db: AsyncSession = Depends(get_async_db),
) -> list[EmailIntakeDetailsResponse]:
    """Retrieves all email intake records currently in MANUAL_REVIEW status.

    Only accessible by ADMIN and FINANCE_MANAGER roles.
    """
    repo = EmailIntakeRepository(db)
    items = await repo.list_manual_review(limit=limit, offset=offset)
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
    db: AsyncSession = Depends(get_async_db),
) -> dict[str, str]:
    """Manually triggers Gmail polling, email classification, and routing workflow.

    Accessible by finance users from the dashboard poll button.
    """
    from src.core.services.audit_service import AuditService
    from src.core.services.email_classification_agent import (
        EmailIntakeClassificationAgent,
    )
    from src.core.services.payment_matching_trigger_service import (
        PaymentMatchingTriggerService,
    )
    from src.core.services.payment_upload_service import PaymentUploadService
    from src.core.services.routing_service import RoutingService
    from src.data.repositories.audit_repository import AuditRepository
    from src.data.repositories.payment_upload_repository import (
        PaymentUploadRepository,
    )
    from src.handlers.http_clients.dispute_service.dispute_service_client import (
        DisputeServiceClient,
    )

    # Instantiate services programmatically for route trigger
    payment_repo = PaymentUploadRepository(db)
    audit_service = AuditService(AuditRepository(db))
    trigger_service = PaymentMatchingTriggerService()

    upload_service = PaymentUploadService(
        payment_upload_repository=payment_repo,
        matching_trigger_service=trigger_service,
        audit_service=audit_service,
    )

    agent = EmailIntakeClassificationAgent()
    client = DisputeServiceClient()
    routing = RoutingService(
        payment_upload_service=upload_service,
        dispute_service_client=client,
        audit_service=audit_service,
    )

    service = EmailIntakeService(
        classification_agent=agent,
        routing_service=routing,
    )

    # Run the poller task asynchronously inside the background tasks (or block wait for quick execution)
    await service.process_unread_emails()

    return {"status": "SUCCESS", "message": "Email intake polling executed."}
