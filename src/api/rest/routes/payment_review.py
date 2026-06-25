from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from src.api.rest.dependencies import get_payment_repository, get_payment_review_service
from src.core.exceptions.business_exceptions import ValidationException
from src.core.security.dependencies import require_roles
from src.core.services.review_service import PaymentReviewService
from src.data.repositories.payment_repository import PaymentRepository
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.payment_review import (
    PaymentResponse,
    PaymentReviewApproveRequest,
    PaymentReviewResponse,
)

router = APIRouter(tags=["Payment Matching Human Reviews"])


@router.get(
    "/payment-reviews",
    response_model=list[PaymentReviewResponse],
    summary="List pending payment review queue items",
)
async def list_payment_reviews(
    limit: int = 100,
    offset: int = 0,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    review_service: PaymentReviewService = Depends(get_payment_review_service),
):
    """Lists recent payment reviews currently pending manual action.

    Args:
        limit: Maximum number of items.
        offset: Offset cursor.
        current_user: Logged-in user context.
        review_service: PaymentReviewService instance.

    Returns:
        List of PaymentReviewResponse objects.
    """
    reviews = await review_service.list_all_reviews(limit=limit, offset=offset)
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
    payment_repo: PaymentRepository = Depends(get_payment_repository),
):
    """Retrieves metadata of a specific payment record.

    Args:
        id: UUID of the payment record.
        current_user: Logged-in user context.
        payment_repo: PaymentRepository instance.

    Returns:
        PaymentResponse details.
    """
    payment = await payment_repo.get_by_id(id)
    if not payment:
        raise HTTPException(status_code=404, detail=f"Payment with ID {id} not found.")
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
    payment_repo: PaymentRepository = Depends(get_payment_repository),
):
    """Retrieves payment metadata by payment reference."""
    from sqlalchemy import select

    from src.data.models.postgres.payment import Payment

    result = await payment_repo.db.execute(
        select(Payment)
        .where(Payment.payment_reference == reference, Payment.is_deleted.is_(False))
        .order_by(Payment.created_at.desc())
    )
    payment = result.scalars().first()
    if not payment:
        raise HTTPException(status_code=404, detail="Payment reference not found.")
    return payment
