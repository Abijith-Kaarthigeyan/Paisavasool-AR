from uuid import UUID

from rapidfuzz import fuzz

from src.core.exceptions.business_exceptions import ValidationException
from src.core.services.audit_service import AuditService
from src.core.services.normalization_service import NormalizationService
from src.core.services.settlement_service import SettlementService
from src.data.models.postgres.payment_review_queue import PaymentReviewQueue
from src.data.models.postgres.review_queue import ReviewQueue
from src.data.repositories.customer_repository import CustomerRepository
from src.data.repositories.payment_repository import PaymentRepository
from src.data.repositories.payment_review_queue_repository import (
    PaymentReviewQueueRepository,
)
from src.data.repositories.payment_upload_repository import PaymentUploadRepository
from src.data.repositories.review_repository import ReviewRepository
from src.observability.logging.logger import logger


class ReviewService:
    def __init__(self, review_repository: ReviewRepository):
        self.review_repository = review_repository

    async def create_review_item(
        self,
        *,
        batch_id: UUID,
        invoice_id: UUID | None,
        review_reason: str,
        assigned_to: UUID | None = None,
        batch_file_id: UUID | None = None,
        proposed_invoice_json: dict | None = None,
    ) -> ReviewQueue:
        """Pushes an invoice or extraction failure to the review queue."""
        logger.info(
            "Creating review item in queue: batch_id=%s, invoice_id=%s, reason=%s",
            batch_id,
            invoice_id,
            review_reason,
        )
        return await self.review_repository.create_review_item(
            batch_id=batch_id,
            invoice_id=invoice_id,
            review_reason=review_reason,
            assigned_to=assigned_to,
            batch_file_id=batch_file_id,
            proposed_invoice_json=proposed_invoice_json,
        )

    async def list_review_queue(self) -> list[ReviewQueue]:
        """Lists all items in the review queue."""
        return await self.review_repository.list_review_items()


class PaymentReviewService:
    """Service responsible for human review workflows for Payment matching."""

    def __init__(
        self,
        payment_review_repository: PaymentReviewQueueRepository,
        payment_repository: PaymentRepository,
        payment_upload_repository: PaymentUploadRepository,
        settlement_service: SettlementService,
        audit_service: AuditService,
        customer_repository: CustomerRepository | None = None,
    ):
        """Initializes the payment review service.

        Args:
            payment_review_repository: Repository for review queue.
            payment_repository: Repository for payments.
            payment_upload_repository: Repository for payment uploads.
            settlement_service: Service for settlement logic.
            audit_service: Audit logging service.
            customer_repository: Optional Repository for customers.
        """
        self.payment_review_repository = payment_review_repository
        self.payment_repository = payment_repository
        self.payment_upload_repository = payment_upload_repository
        self.settlement_service = settlement_service
        self.audit_service = audit_service
        self.customer_repository = customer_repository

    async def create_review_item(
        self,
        *,
        payment_id: UUID,
        review_reason: str,
        confidence: float,
        assigned_to: UUID | None = None,
    ) -> PaymentReviewQueue:
        """Creates a pending review item.

        Args:
            payment_id: UUID of the payment.
            review_reason: Reason for review.
            confidence: Matching confidence.
            assigned_to: Assignee UUID.

        Returns:
            The created PaymentReviewQueue item.
        """
        logger.info(
            "Creating payment review item for payment: %s, reason: %s",
            payment_id,
            review_reason,
        )
        return await self.payment_review_repository.create_review_item(
            payment_id=payment_id,
            review_reason=review_reason,
            confidence=confidence,
            assigned_to=assigned_to,
        )

    async def list_pending_reviews(self) -> list[PaymentReviewQueue]:
        """Lists pending payment review items."""
        return await self.payment_review_repository.list_pending()

    async def list_all_reviews(
        self,
        limit: int = 100,
        offset: int = 0,
        *,
        status: str | None = None,
        reason: str | None = None,
        search: str | None = None,
        confidence: str | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
    ) -> tuple[list[PaymentReviewQueue], int]:
        """Lists all payment review items with top 5 customer match suggestions."""
        reviews, total = await self.payment_review_repository.list_all(
            limit=limit,
            offset=offset,
            status=status,
            reason=reason,
            search=search,
            confidence=confidence,
            sort_by=sort_by,
            sort_order=sort_order,
        )
        if self.customer_repository:
            # Query all active customers to rank using fuzzy logic
            customers, _ = await self.customer_repository.list_all(limit=1000)

            # Pre-normalize customer candidates for efficiency
            candidate_list = []
            for cust in customers:
                norm_name = NormalizationService.normalize_customer_name(
                    cust.customer_name
                )
                norm_aliases = (
                    [
                        NormalizationService.normalize_customer_name(alias.alias_name)
                        for alias in cust.aliases
                    ]
                    if cust.aliases
                    else []
                )
                candidate_list.append(
                    {
                        "customer": cust,
                        "norm_name": norm_name,
                        "norm_aliases": norm_aliases,
                    }
                )

            for r in reviews:
                if not r.payment:
                    r.suggested_candidates = []
                    continue

                ext_name = r.payment.customer_name_original
                norm_ext = NormalizationService.normalize_customer_name(ext_name)

                scores = []
                for cand in candidate_list:
                    score = float(fuzz.token_set_ratio(norm_ext, cand["norm_name"]))
                    for norm_alias in cand["norm_aliases"]:
                        alias_score = float(fuzz.token_set_ratio(norm_ext, norm_alias))
                        if alias_score > score:
                            score = alias_score
                    scores.append((cand["customer"], score))

                # Sort by similarity score descending, and stabilize by customer code
                scores.sort(key=lambda x: (-x[1], x[0].customer_code or ""))

                # Select top 5 match candidates
                top_5 = scores[:5]

                r.suggested_candidates = [
                    {
                        "customer_id": cust.id,
                        "customer_name": cust.customer_name,
                        "customer_code": cust.customer_code,
                        "confidence": score,
                    }
                    for cust, score in top_5
                ]
        else:
            for r in reviews:
                r.suggested_candidates = []
        return reviews, total

    async def list_review_filter_options(self) -> dict[str, list[str]]:
        """Returns distinct values used by payment review list filters."""
        reasons = await self.payment_review_repository.list_distinct_reasons()
        return {"reasons": reasons}

    async def approve_payment_review(
        self,
        *,
        review_id: UUID,
        resolved_customer_id: UUID | None = None,
        explicit_allocations: list[dict] | None = None,
        user_id: UUID,
    ) -> dict:
        """Manually approves a pending payment matching review.

        Performs payment settlement and updates statuses in a transaction.

        Args:
            review_id: UUID of the review queue item.
            resolved_customer_id: Customer resolved by reviewer.
            explicit_allocations: Detailed invoice allocations.
            user_id: ID of the reviewer.

        Returns:
            Settlement summary dictionary.
        """
        logger.info("Approving payment review %s by user %s", review_id, user_id)
        review_item = await self.payment_review_repository.get_by_id(review_id)
        if not review_item:
            raise ValidationException(f"Review item {review_id} not found.")

        if review_item.status != "PENDING":
            raise ValidationException(
                f"Review item {review_id} is already in status: {review_item.status}"
            )

        payment_id = review_item.payment_id

        # 1. Update review status
        await self.payment_review_repository.update_status(review_id, "APPROVED")

        # 2. Settle payment
        settlement_summary = await self.settlement_service.settle_payment(
            payment_id=payment_id,
            resolved_customer_id=resolved_customer_id,
            explicit_allocations=explicit_allocations,
            decision_status="MANUALLY_APPROVED",
            decision_reason=f"Approved manually by user {user_id}. Reason: {review_item.review_reason}",
            user_id=user_id,
        )

        # 3. Retrieve payment and update payment upload status to MATCHED
        payment = await self.payment_repository.get_by_id(payment_id)
        if payment:
            upload = await self.payment_upload_repository.get_by_id(
                payment.payment_upload_id
            )
            if upload:
                upload.status = "MATCHED"
                await self.payment_upload_repository.update_payment_upload(upload)

        return settlement_summary

    async def reject_payment_review(
        self,
        *,
        review_id: UUID,
        user_id: UUID,
    ) -> None:
        """Manually rejects a pending payment matching review.

        Args:
            review_id: UUID of the review queue item.
            user_id: ID of the reviewer.
        """
        logger.info("Rejecting payment review %s by user %s", review_id, user_id)
        review_item = await self.payment_review_repository.get_by_id(review_id)
        if not review_item:
            raise ValidationException(f"Review item {review_id} not found.")

        if review_item.status != "PENDING":
            raise ValidationException(
                f"Review item {review_id} is already in status: {review_item.status}"
            )

        payment_id = review_item.payment_id

        # 1. Update review status to REJECTED
        await self.payment_review_repository.update_status(review_id, "REJECTED")

        # 2. Update payment status to REJECTED
        payment = await self.payment_repository.get_by_id(payment_id)
        if payment:
            payment.status = "REJECTED"
            await self.payment_repository.update_payment(payment)

            # Update upload status to FAILED
            upload = await self.payment_upload_repository.get_by_id(
                payment.payment_upload_id
            )
            if upload:
                upload.status = "FAILED"
                upload.error_message = "Payment matching rejected by human reviewer."
                await self.payment_upload_repository.update_payment_upload(upload)

        # 3. Record Audit Logs
        await self.audit_service.log_event(
            action="PAYMENT_REJECTED",
            entity_type="Payment",
            entity_id=payment_id,
            user_id=user_id,
            metadata={"review_id": str(review_id)},
        )
