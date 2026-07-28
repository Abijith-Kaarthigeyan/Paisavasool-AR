from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from src.api.rest.dependencies import get_payment_review_service, get_payment_service
from src.core.exceptions.business_exceptions import ValidationException
from src.core.security.dependencies import require_roles
from src.core.services.payment_service import PaymentService
from src.core.services.review_service import PaymentReviewService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.payment_review import (
    PaymentResponse,
    PaymentReviewApproveRequest,
    PaymentReviewResponse,
)

router = APIRouter(tags=["Payment Matching Human Reviews"])

_finance_roles = require_roles(
    [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
)


@router.get(
    "/payment-reviews/filter-options",
    summary="Distinct filter values for payment review list",
)
async def payment_review_filter_options(
    current_user: TokenPayload = Depends(_finance_roles),
    review_service: PaymentReviewService = Depends(get_payment_review_service),
):
    return await review_service.list_review_filter_options()


@router.get(
    "/payment-reviews",
    response_model=list[PaymentReviewResponse],
    summary="List pending payment review queue items",
)
async def list_payment_reviews(
    response: Response,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    status: str | None = Query(None, description="Filter by review status"),
    reason: str | None = Query(None, description="Exact match on review reason"),
    search: str | None = Query(
        None, description="Search reason or suggested customer name/code"
    ),
    confidence: str | None = Query(
        None, description="Confidence band: high, medium, or low"
    ),
    sort_by: str | None = Query(
        None,
        description="Allowlisted sort column: created_at, confidence, status, review_reason",
    ),
    sort_order: str | None = Query(
        "desc", description="Sort direction: asc or desc (default desc)"
    ),
    current_user: TokenPayload = Depends(_finance_roles),
    review_service: PaymentReviewService = Depends(get_payment_review_service),
):
    """Lists payment reviews with optional server-side filters."""
    reviews, total = await review_service.list_all_reviews(
        limit=limit,
        offset=offset,
        status=status,
        reason=reason,
        search=search,
        confidence=confidence,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    response.headers["X-Total-Count"] = str(total)
    return [PaymentReviewResponse.model_validate(r) for r in reviews]


@router.post(
    "/payment-reviews/{id}/approve",
    summary="Manually resolve and approve a pending payment review match",
)
async def approve_payment_review(
    id: UUID,
    payload: PaymentReviewApproveRequest,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    review_service: PaymentReviewService = Depends(get_payment_review_service),
):
    """Settle an ambiguous payment match manually.

    Updates invoices and generates customer credits as necessary in a single transaction.

    Args:
        id: UUID of the review queue item.
        payload: Customer resolution and allocation selections.
        current_user: Logged-in user context.
        review_service: PaymentReviewService instance.

    Returns:
        Summary of the finalized allocations.
    """
    allocations = None
    if payload.explicit_allocations:
        allocations = [
            {"invoice_id": str(alloc.invoice_id), "amount": alloc.amount}
            for alloc in payload.explicit_allocations
        ]

    try:
        summary = await review_service.approve_payment_review(
            review_id=id,
            resolved_customer_id=payload.resolved_customer_id,
            explicit_allocations=allocations,
            user_id=current_user.sub,
        )
        return summary
    except ValidationException as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post(
    "/payment-reviews/{id}/reject",
    summary="Manually reject a pending payment match",
)
async def reject_payment_review(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    review_service: PaymentReviewService = Depends(get_payment_review_service),
):
    """Rejects the payment match and transitions statuses to FAILED/REJECTED.

    Args:
        id: UUID of the review queue item.
        current_user: Logged-in user context.
        review_service: PaymentReviewService instance.

    Returns:
        A dict with status of operation.
    """
    try:
        await review_service.reject_payment_review(
            review_id=id,
            user_id=current_user.sub,
        )
        return {"status": "REJECTED", "message": "Review rejected successfully."}
    except ValidationException as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get(
    "/payments/{id}",
    response_model=PaymentResponse,
    summary="Get payment metadata details by ID",
)
async def get_payment(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    payment_service: PaymentService = Depends(get_payment_service),
):
    """Retrieves metadata of a specific payment record.

    Args:
        id: UUID of the payment record.
        current_user: Logged-in user context.
        payment_service: PaymentService instance.

    Returns:
        PaymentResponse details.
    """
    payment = await payment_service.get_payment(id)
    return PaymentResponse.model_validate(payment)


@router.get(
    "/payments/search/reference",
    response_model=PaymentResponse,
    summary="Search for a payment by reference number",
)
async def search_payment_by_reference(
    reference: str,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    payment_service: PaymentService = Depends(get_payment_service),
):
    """Retrieves payment metadata by payment reference."""
    payment = await payment_service.get_payment_by_reference(reference)
    return PaymentResponse.model_validate(payment)
