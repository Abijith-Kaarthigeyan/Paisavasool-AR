"""Service for resolving duplicate invoice upload review items."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import UUID

from src.core.exceptions.business_exceptions import ValidationException
from src.core.services.audit_service import AuditService
from src.core.services.invoice_amendment_service import InvoiceAmendmentService
from src.core.services.invoice_diff_utils import (
    build_upload_amend_payload,
    invoice_has_changes,
    normalize_invoice_from_db,
    normalize_invoice_from_record,
)
from src.data.repositories.batch_repository import BatchRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.review_repository import ReviewRepository
from src.observability.logging.logger import logger


class DuplicateUploadReviewService:
    def __init__(
        self,
        *,
        review_repository: ReviewRepository,
        invoice_repository: InvoiceRepository,
        batch_repository: BatchRepository,
        amendment_service: InvoiceAmendmentService,
        audit_service: AuditService,
    ):
        self.review_repository = review_repository
        self.invoice_repository = invoice_repository
        self.batch_repository = batch_repository
        self.amendment_service = amendment_service
        self.audit_service = audit_service

    async def list_by_batch(self, batch_id: UUID) -> list:
        return await self.review_repository.list_by_batch_id(batch_id)

    async def get_duplicate_context(self, review_id: UUID) -> dict:
        review_item = await self.review_repository.get_by_id(review_id)
        if not review_item:
            raise ValidationException(f"Review item {review_id} not found.")
        if review_item.review_reason != "DUPLICATE_INVOICE":
            raise ValidationException("Review item is not a duplicate invoice upload.")
        if not review_item.invoice_id:
            raise ValidationException("Duplicate review is missing linked invoice.")
        if not review_item.proposed_invoice_json:
            raise ValidationException(
                "Duplicate review is missing proposed invoice data."
            )

        invoice = await self.invoice_repository.get_by_id(review_item.invoice_id)
        if not invoice:
            raise ValidationException("Linked invoice not found.")

        items = await self.invoice_repository.get_invoice_items(review_item.invoice_id)
        customer_name = ""
        if invoice.customer:
            customer_name = invoice.customer.customer_name

        current = normalize_invoice_from_db(invoice, items, customer_name=customer_name)
        proposed = normalize_invoice_from_record(review_item.proposed_invoice_json)
        has_changes = invoice_has_changes(current, proposed)

        return {
            "review_id": review_item.id,
            "batch_id": review_item.batch_id,
            "batch_file_id": review_item.batch_file_id,
            "status": review_item.status,
            "review_reason": review_item.review_reason,
            "current_version": invoice.current_version,
            "invoice_id": invoice.id,
            "invoice_number": invoice.invoice_number,
            "current_invoice": current,
            "proposed_invoice": proposed,
            "has_changes": has_changes,
        }

    async def _ensure_pending_duplicate(self, review_id: UUID):
        review_item = await self.review_repository.get_by_id(review_id)
        if not review_item:
            raise ValidationException(f"Review item {review_id} not found.")
        if review_item.review_reason != "DUPLICATE_INVOICE":
            raise ValidationException("Review item is not a duplicate invoice upload.")
        if review_item.status != "PENDING":
            raise ValidationException(
                f"Review item {review_id} is already in status: {review_item.status}"
            )
        if not review_item.invoice_id or not review_item.proposed_invoice_json:
            raise ValidationException("Duplicate review is missing required data.")
        return review_item

    async def approve_duplicate(
        self,
        *,
        review_id: UUID,
        user_id: UUID,
        notes: str | None = None,
    ) -> dict:
        review_item = await self._ensure_pending_duplicate(review_id)
        context = await self.get_duplicate_context(review_id)
        if not context["has_changes"]:
            raise ValidationException(
                "No changes detected between upload and existing invoice. "
                "Reject the duplicate instead of approving."
            )

        change_reason = notes or "Duplicate upload approved by associate"
        amend_payload = build_upload_amend_payload(
            review_item.proposed_invoice_json,
            change_reason=change_reason,
            created_by=str(user_id),
        )
        result = await self.amendment_service.amend_invoice(
            review_item.invoice_id,
            amendment_payload=amend_payload,
            change_reason=change_reason,
            change_source="UPLOAD_AMENDMENT",
            created_by=str(user_id),
        )
        await self._finalize_resolution(
            review_item=review_item,
            user_id=user_id,
            status="RESOLVED",
            notes=notes,
            file_status="IMPORTED",
        )
        await self.audit_service.log_action(
            action="DUPLICATE_UPLOAD_AMENDED",
            entity_type="Invoice",
            entity_id=review_item.invoice_id,
            user_id=user_id,
            metadata={
                "review_id": str(review_id),
                "version": result.get("version"),
            },
        )
        logger.info("Duplicate upload %s approved by user %s", review_id, user_id)
        return result

    async def edit_and_apply_duplicate(
        self,
        *,
        review_id: UUID,
        user_id: UUID,
        amended_invoice_json: dict,
        notes: str | None = None,
    ) -> dict:
        review_item = await self._ensure_pending_duplicate(review_id)
        invoice = await self.invoice_repository.get_by_id(review_item.invoice_id)
        if not invoice:
            raise ValidationException("Linked invoice not found.")

        items = await self.invoice_repository.get_invoice_items(review_item.invoice_id)
        customer_name = invoice.customer.customer_name if invoice.customer else ""
        current = normalize_invoice_from_db(invoice, items, customer_name=customer_name)
        proposed = normalize_invoice_from_record(amended_invoice_json)
        if not invoice_has_changes(current, proposed):
            raise ValidationException(
                "No changes detected in edited invoice. Reject the duplicate instead."
            )

        change_reason = notes or "Duplicate upload edited and applied by associate"
        amend_payload = build_upload_amend_payload(
            amended_invoice_json,
            change_reason=change_reason,
            created_by=str(user_id),
        )
        result = await self.amendment_service.amend_invoice(
            review_item.invoice_id,
            amendment_payload=amend_payload,
            change_reason=change_reason,
            change_source="UPLOAD_AMENDMENT",
            created_by=str(user_id),
        )
        await self._finalize_resolution(
            review_item=review_item,
            user_id=user_id,
            status="RESOLVED",
            notes=notes,
            file_status="IMPORTED",
        )
        await self.audit_service.log_action(
            action="DUPLICATE_UPLOAD_AMENDED",
            entity_type="Invoice",
            entity_id=review_item.invoice_id,
            user_id=user_id,
            metadata={
                "review_id": str(review_id),
                "version": result.get("version"),
                "edited": True,
            },
        )
        return result

    async def reject_duplicate(
        self,
        *,
        review_id: UUID,
        user_id: UUID,
        notes: str | None = None,
    ) -> None:
        review_item = await self._ensure_pending_duplicate(review_id)
        await self._finalize_resolution(
            review_item=review_item,
            user_id=user_id,
            status="REJECTED",
            notes=notes,
            file_status="FAILED",
            failure_reason="DUPLICATE_REJECTED",
        )
        await self.audit_service.log_action(
            action="DUPLICATE_UPLOAD_REJECTED",
            entity_type="ReviewQueue",
            entity_id=review_id,
            user_id=user_id,
            metadata={"notes": notes},
        )

    async def _finalize_resolution(
        self,
        *,
        review_item,
        user_id: UUID,
        status: str,
        notes: str | None,
        file_status: str,
        failure_reason: str | None = None,
    ) -> None:
        now = datetime.now(UTC)
        await self.review_repository.update_status(
            review_item.id,
            status,
            resolved_by=user_id,
            resolved_at=now,
            resolution_notes=notes,
        )

        batch = await self.batch_repository.get_by_id(review_item.batch_id)
        if batch and batch.pending_review_count > 0:
            batch.pending_review_count -= 1
            if status == "RESOLVED":
                batch.success_count += 1
            elif status == "REJECTED":
                batch.failed_count += 1
            await self.batch_repository.update_batch(batch)

        if review_item.batch_file_id:
            error_message = None
            if failure_reason:
                error_payload = {
                    "reason": failure_reason,
                    "review_item_id": str(review_item.id),
                    "notes": notes or "",
                }
                error_message = json.dumps(error_payload)
            await self.batch_repository.update_batch_file_status(
                review_item.batch_file_id,
                status=file_status,
                error_message=error_message,
            )
