from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from src.core.exceptions.business_exceptions import (
    InvoiceNotFoundException,
    ValidationException,
)
from src.core.services.aging_calculation_service import AgingCalculationService
from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.invoice_status_resolver import InvoiceStatusResolver
from src.data.models.postgres.invoice import Invoice
from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.customer_credit_repository import CustomerCreditRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.invoice_version_repository import InvoiceVersionRepository
from src.data.repositories.payment_match_repository import PaymentMatchRepository
from src.observability.logging.logger import logger

SYSTEM_USER_ID = UUID("00000000-0000-0000-0000-000000000001")


class InvoiceAmendmentService:
    """Applies invoice amendments with version history and downstream consistency."""

    def __init__(
        self,
        *,
        invoice_repository: InvoiceRepository,
        invoice_version_repository: InvoiceVersionRepository,
        payment_match_repository: PaymentMatchRepository,
        collection_case_repository: CollectionCaseRepository,
        collection_case_service: CollectionCaseService,
        collection_activity_service: CollectionActivityService,
        aging_snapshot_repository: AgingSnapshotRepository,
        customer_credit_repository: CustomerCreditRepository,
        audit_service: AuditService,
    ):
        self.invoice_repository = invoice_repository
        self.invoice_version_repository = invoice_version_repository
        self.payment_match_repository = payment_match_repository
        self.collection_case_repository = collection_case_repository
        self.collection_case_service = collection_case_service
        self.collection_activity_service = collection_activity_service
        self.aging_snapshot_repository = aging_snapshot_repository
        self.customer_credit_repository = customer_credit_repository
        self.audit_service = audit_service

    @staticmethod
    def _parse_date(value: Any, fallback: date) -> date:
        if isinstance(value, date) and not isinstance(value, datetime):
            return value
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, str) and value.strip():
            return date.fromisoformat(value.strip()[:10])
        return fallback

    @staticmethod
    def _invoice_snapshot(invoice: Invoice) -> dict:
        return {
            "invoice_number": invoice.invoice_number,
            "customer_id": str(invoice.customer_id),
            "invoice_date": invoice.invoice_date.isoformat(),
            "due_date": invoice.due_date.isoformat(),
            "currency": invoice.currency,
            "subtotal_amount": float(invoice.subtotal_amount),
            "tax_amount": float(invoice.tax_amount),
            "total_amount": float(invoice.total_amount),
            "outstanding_amount": float(invoice.outstanding_amount),
            "status": invoice.status,
        }

    @staticmethod
    def _items_snapshot(items: list) -> list[dict]:
        return [
            {
                "description": item.description,
                "quantity": float(item.quantity),
                "unit_price": float(item.unit_price),
                "amount": float(item.amount),
            }
            for item in items
        ]

    @staticmethod
    def _normalize_items(payload: dict) -> list[dict]:
        raw_items = payload.get("items") or payload.get("invoice_items") or []
        if not raw_items:
            raise ValidationException("Amendment payload must include line items.")
        normalized: list[dict] = []
        for row in raw_items:
            normalized.append(
                {
                    "description": str(
                        row.get("description") or row.get("product_name") or ""
                    ),
                    "quantity": float(row.get("quantity", 0)),
                    "unit_price": float(row.get("unit_price", 0)),
                    "amount": float(row.get("amount", row.get("line_amount", 0))),
                }
            )
        return normalized

    async def amend_from_request(
        self,
        invoice_id: UUID,
        request_payload: dict,
        *,
        default_created_by: str,
    ) -> dict:
        amendment_dict = dict(request_payload)
        items = amendment_dict.pop("items", [])
        meta = {
            "change_reason": amendment_dict.pop("change_reason", None),
            "change_source": amendment_dict.pop("change_source", "DISPUTE_AMENDMENT"),
            "dispute_id": amendment_dict.pop("dispute_id", None),
            "recommendation_id": amendment_dict.pop("recommendation_id", None),
            "created_by": amendment_dict.pop("created_by", default_created_by),
        }
        amendment_dict["items"] = list(items)
        return await self.amend_invoice(
            invoice_id,
            amendment_payload=amendment_dict,
            **meta,
        )

    async def amend_invoice(
        self,
        invoice_id: UUID,
        *,
        amendment_payload: dict,
        change_reason: str | None = None,
        change_source: str = "DISPUTE_AMENDMENT",
        dispute_id: UUID | None = None,
        recommendation_id: UUID | None = None,
        created_by: str = "dispute-service",
        current_datetime: datetime | None = None,
    ) -> dict:
        invoice = await self.invoice_repository.get_by_id(invoice_id)
        if not invoice:
            raise InvoiceNotFoundException(f"Invoice with ID {invoice_id} not found.")
        if invoice.status == "CANCELLED":
            raise ValidationException("Cannot amend a cancelled invoice.")

        now = current_datetime or datetime.now(UTC)
        today = now.date()
        items = await self.invoice_repository.get_invoice_items(invoice_id)

        await self.invoice_version_repository.create_version(
            invoice_id=invoice_id,
            version_number=invoice.current_version,
            invoice_snapshot=self._invoice_snapshot(invoice),
            items_snapshot=self._items_snapshot(items),
            change_reason=change_reason,
            change_source=change_source,
            dispute_id=dispute_id,
            recommendation_id=recommendation_id,
            created_by=created_by,
        )

        normalized_items = self._normalize_items(amendment_payload)
        await self.invoice_repository.replace_invoice_items(
            invoice_id, normalized_items
        )

        old_total = float(invoice.total_amount)
        old_outstanding = float(invoice.outstanding_amount)
        old_status = invoice.status

        invoice.subtotal_amount = float(
            amendment_payload.get("subtotal_amount", invoice.subtotal_amount)
        )
        invoice.tax_amount = float(
            amendment_payload.get("tax_amount", invoice.tax_amount)
        )
        invoice.total_amount = float(
            amendment_payload.get(
                "total_amount", invoice.subtotal_amount + invoice.tax_amount
            )
        )
        invoice.invoice_date = self._parse_date(
            amendment_payload.get("invoice_date"), invoice.invoice_date
        )
        invoice.due_date = self._parse_date(
            amendment_payload.get("due_date"), invoice.due_date
        )
        if amendment_payload.get("currency"):
            invoice.currency = str(amendment_payload["currency"])

        paid_amount = await self.payment_match_repository.get_total_paid_for_invoice(
            invoice_id
        )
        raw_outstanding = float(invoice.total_amount) - paid_amount
        credit_amount = 0.0
        if raw_outstanding < -InvoiceStatusResolver.EPSILON:
            credit_amount = abs(raw_outstanding)
            raw_outstanding = 0.0

        invoice.outstanding_amount = InvoiceStatusResolver.normalize_outstanding(
            raw_outstanding
        )
        invoice.status = InvoiceStatusResolver.resolve_status(
            outstanding_amount=invoice.outstanding_amount,
            total_amount=float(invoice.total_amount),
            due_date=invoice.due_date,
            today=today,
        )
        invoice.current_version += 1
        await self.invoice_repository.update_invoice(invoice)

        customer_credit_id = None
        if credit_amount > InvoiceStatusResolver.EPSILON:
            matches = await self.payment_match_repository.get_matches_by_invoice_id(
                invoice_id
            )
            if matches:
                latest_payment_id = matches[-1].payment_id
                credit = await self.customer_credit_repository.create_credit(
                    customer_id=invoice.customer_id,
                    payment_id=latest_payment_id,
                    credit_amount=round(credit_amount, 2),
                    status="AVAILABLE",
                )
                customer_credit_id = str(credit.id)

        await self._sync_collections(invoice, now=now, today=today)

        await self.audit_service.log_event(
            action="INVOICE_AMENDED",
            entity_type="Invoice",
            entity_id=invoice_id,
            user_id=SYSTEM_USER_ID,
            metadata={
                "version": invoice.current_version,
                "old_total": old_total,
                "new_total": float(invoice.total_amount),
                "old_outstanding": old_outstanding,
                "new_outstanding": float(invoice.outstanding_amount),
                "old_status": old_status,
                "new_status": invoice.status,
                "dispute_id": str(dispute_id) if dispute_id else None,
                "credit_amount": credit_amount,
            },
        )

        logger.info(
            "Invoice %s amended to version %s (status=%s, outstanding=%s)",
            invoice.invoice_number,
            invoice.current_version,
            invoice.status,
            invoice.outstanding_amount,
        )

        return {
            "invoice_id": str(invoice_id),
            "invoice_number": invoice.invoice_number,
            "version": invoice.current_version,
            "total_amount": float(invoice.total_amount),
            "outstanding_amount": float(invoice.outstanding_amount),
            "status": invoice.status,
            "paid_amount": paid_amount,
            "credit_amount": credit_amount,
            "customer_credit_id": customer_credit_id,
        }

    async def _sync_collections(
        self, invoice: Invoice, *, now: datetime, today: date
    ) -> None:
        bucket = AgingCalculationService.calculate_bucket(invoice.due_date, today)
        priority = AgingCalculationService.calculate_priority(bucket)

        await self.aging_snapshot_repository.create_or_update_snapshot(
            snapshot_date=today,
            customer_id=invoice.customer_id,
            invoice_id=invoice.id,
            outstanding_amount=float(invoice.outstanding_amount),
            aging_bucket=bucket,
        )

        case = await self.collection_case_repository.get_active_by_invoice_id(
            invoice.id
        )
        if not case:
            closed_cases = (
                await self.collection_case_repository.get_cases_by_invoice_id(
                    invoice.id
                )
            )
            case = closed_cases[0] if closed_cases else None

        if invoice.status == "PAID":
            if case and case.status != "CLOSED":
                await self.collection_case_service.close_case(
                    case.id, now, reason="PAYMENT"
                )
            return

        if not case:
            if bucket != "CURRENT" and invoice.outstanding_amount > 0:
                case = await self.collection_case_service.create_case(
                    invoice_id=invoice.id,
                    customer_id=invoice.customer_id,
                    outstanding_amount_snapshot=float(invoice.outstanding_amount),
                    aging_bucket=bucket,
                    priority=priority,
                )
        else:
            old_bucket = case.aging_bucket
            # Never lower the contacted-amount baseline (used for collected/
            # effectiveness). Raise it only when the amendment increases debt.
            case.outstanding_amount_snapshot = max(
                float(case.outstanding_amount_snapshot),
                float(invoice.outstanding_amount),
            )
            case.aging_bucket = bucket
            case.priority = priority
            if case.status == "CLOSED":
                case.status = "IN_PROGRESS"
                case.closed_at = None
            elif case.status == "DISPUTED":
                case.status = "IN_PROGRESS"
            await self.collection_case_repository.update_collection_case(case)

            if old_bucket != bucket:
                await self.collection_activity_service.create_activity(
                    collection_case_id=case.id,
                    activity_type="AGING_BUCKET_CHANGED",
                    notes=f"Bucket changed from {old_bucket} to {bucket} after invoice amendment.",
                )

            await self.collection_activity_service.create_activity(
                collection_case_id=case.id,
                activity_type="INVOICE_AMENDED",
                notes=(
                    f"Invoice amended to version {invoice.current_version}. "
                    f"Outstanding: {invoice.outstanding_amount}."
                ),
            )

    async def list_versions(self, invoice_id: UUID) -> list[dict]:
        invoice = await self.invoice_repository.get_by_id(invoice_id)
        if not invoice:
            raise InvoiceNotFoundException(f"Invoice with ID {invoice_id} not found.")

        versions = await self.invoice_version_repository.list_by_invoice_id(invoice_id)
        result = [
            {
                "version_number": v.version_number,
                "change_reason": v.change_reason,
                "change_source": v.change_source,
                "dispute_id": str(v.dispute_id) if v.dispute_id else None,
                "recommendation_id": (
                    str(v.recommendation_id) if v.recommendation_id else None
                ),
                "created_by": v.created_by,
                "created_at": v.created_at.isoformat(),
                "is_current": False,
            }
            for v in versions
        ]
        result.append(
            {
                "version_number": invoice.current_version,
                "change_reason": None,
                "change_source": "CURRENT",
                "dispute_id": None,
                "recommendation_id": None,
                "created_by": None,
                "created_at": invoice.updated_at.isoformat(),
                "is_current": True,
            }
        )
        return result

    async def get_version_snapshot(self, invoice_id: UUID, version_number: int) -> dict:
        invoice = await self.invoice_repository.get_by_id(invoice_id)
        if not invoice:
            raise InvoiceNotFoundException(f"Invoice with ID {invoice_id} not found.")

        if version_number == invoice.current_version:
            items = await self.invoice_repository.get_invoice_items(invoice_id)
            return {
                "version_number": version_number,
                "invoice_snapshot": self._invoice_snapshot(invoice),
                "items_snapshot": self._items_snapshot(items),
                "is_current": True,
            }

        version = await self.invoice_version_repository.get_by_invoice_and_version(
            invoice_id, version_number
        )
        if not version:
            raise InvoiceNotFoundException(
                f"Version {version_number} not found for invoice {invoice_id}."
            )
        return {
            "version_number": version.version_number,
            "invoice_snapshot": version.invoice_snapshot,
            "items_snapshot": version.items_snapshot,
            "change_reason": version.change_reason,
            "change_source": version.change_source,
            "dispute_id": str(version.dispute_id) if version.dispute_id else None,
            "recommendation_id": (
                str(version.recommendation_id) if version.recommendation_id else None
            ),
            "created_by": version.created_by,
            "created_at": version.created_at.isoformat(),
            "is_current": False,
        }
