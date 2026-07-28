from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from src.api.rest.dependencies import (
    get_duplicate_upload_review_service,
    get_review_service,
)
from src.core.exceptions.business_exceptions import ValidationException
from src.core.security.dependencies import require_roles
from src.core.services.duplicate_upload_review_service import (
    DuplicateUploadReviewService,
)
from src.core.services.review_service import ReviewService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.review import (
    DuplicateReviewApproveRequest,
    DuplicateReviewContextResponse,
    DuplicateReviewEditRequest,
    DuplicateReviewRejectRequest,
    ReviewQueueListResponse,
    ReviewQueueResponse,
)

router = APIRouter(prefix="/review-queue", tags=["Review Queue"])

ASSOCIATE_ROLES = [
    RoleName.ADMIN,
    RoleName.FINANCE_MANAGER,
    RoleName.FINANCE_ASSOCIATE,
]


@router.get("", response_model=ReviewQueueListResponse)
async def list_review_queue(
    batch_id: UUID | None = Query(None, description="Filter by upload batch ID"),
    current_user: TokenPayload = Depends(require_roles(ASSOCIATE_ROLES)),
    review_service: ReviewService = Depends(get_review_service),
    duplicate_review_service: DuplicateUploadReviewService = Depends(
        get_duplicate_upload_review_service
    ),
):
    """Lists invoice review items, optionally filtered by batch."""
    if batch_id:
        items = await duplicate_review_service.list_by_batch(batch_id)
    else:
        items = await review_service.list_review_queue()
    return ReviewQueueListResponse(
        items=[ReviewQueueResponse.model_validate(item) for item in items]
    )


@router.get(
    "/{review_id}/duplicate-context",
    response_model=DuplicateReviewContextResponse,
)
async def get_duplicate_review_context(
    review_id: UUID,
    current_user: TokenPayload = Depends(require_roles(ASSOCIATE_ROLES)),
    duplicate_review_service: DuplicateUploadReviewService = Depends(
        get_duplicate_upload_review_service
    ),
):
    """Returns current vs proposed invoice data for duplicate upload review."""
    try:
        context = await duplicate_review_service.get_duplicate_context(review_id)
        return DuplicateReviewContextResponse.model_validate(context)
    except ValidationException as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/{review_id}/approve")
async def approve_duplicate_review(
    review_id: UUID,
    payload: DuplicateReviewApproveRequest,
    current_user: TokenPayload = Depends(require_roles(ASSOCIATE_ROLES)),
    duplicate_review_service: DuplicateUploadReviewService = Depends(
        get_duplicate_upload_review_service
    ),
):
    """Approves a duplicate upload and amends the existing invoice."""
    try:
        result = await duplicate_review_service.approve_duplicate(
            review_id=review_id,
            user_id=current_user.sub,
            notes=payload.notes,
        )
        return result
    except ValidationException as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/{review_id}/edit-and-apply")
async def edit_and_apply_duplicate_review(
    review_id: UUID,
    payload: DuplicateReviewEditRequest,
    current_user: TokenPayload = Depends(require_roles(ASSOCIATE_ROLES)),
    duplicate_review_service: DuplicateUploadReviewService = Depends(
        get_duplicate_upload_review_service
    ),
):
    """Applies associate-edited invoice data for a duplicate upload."""
    try:
        result = await duplicate_review_service.edit_and_apply_duplicate(
            review_id=review_id,
            user_id=current_user.sub,
            amended_invoice_json=payload.amended_invoice_json,
            notes=payload.notes,
        )
        return result
    except ValidationException as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/{review_id}/reject")
async def reject_duplicate_review(
    review_id: UUID,
    payload: DuplicateReviewRejectRequest,
    current_user: TokenPayload = Depends(require_roles(ASSOCIATE_ROLES)),
    duplicate_review_service: DuplicateUploadReviewService = Depends(
        get_duplicate_upload_review_service
    ),
):
    """Rejects a duplicate upload without amending the existing invoice."""
    try:
        await duplicate_review_service.reject_duplicate(
            review_id=review_id,
            user_id=current_user.sub,
            notes=payload.notes,
        )
        return {"status": "REJECTED", "message": "Duplicate upload rejected."}
    except ValidationException as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
