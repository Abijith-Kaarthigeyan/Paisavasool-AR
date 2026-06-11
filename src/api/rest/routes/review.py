from fastapi import APIRouter, Depends

from src.api.rest.dependencies import get_review_service
from src.core.security.dependencies import require_roles
from src.core.services.review_service import ReviewService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.review import ReviewQueueListResponse, ReviewQueueResponse

router = APIRouter(prefix="/review-queue", tags=["Review Queue"])


@router.get("", response_model=ReviewQueueListResponse)
async def list_review_queue(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.ADMIN, RoleName.FINANCE_MANAGER])
    ),
    review_service: ReviewService = Depends(get_review_service),
):
    """Retrieves all pending and completed invoice review items. Only available to Admin and Finance Managers."""
    items = await review_service.list_review_queue()
    return ReviewQueueListResponse(
        items=[ReviewQueueResponse.model_validate(item) for item in items]
    )
