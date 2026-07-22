from datetime import UTC, date, datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.exceptions.business_exceptions import (
    BusinessException,
    PromiseValidationException,
)
from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.normalization_service import NormalizationService
from src.core.services.payment_matching_trigger_service import (
    PaymentMatchingTriggerService,
)
from src.core.services.payment_promise_service import PaymentPromiseService
from src.core.services.payment_upload_service import PaymentUploadService
from src.data.models.postgres.email_intake import EmailIntake
from src.data.repositories.collection_activity_repository import (
    CollectionActivityRepository,
)
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.payment_promise_repository import PaymentPromiseRepository
from src.data.repositories.payment_upload_repository import PaymentUploadRepository
from src.handlers.http_clients.dispute_service.dispute_service_client import (
    DisputeServiceClient,
)
from src.observability.logging.logger import logger
from src.observability.metrics import metrics_manager
from src.schemas.email_intake import EmailAttachmentDTO, EmailIntakeDTO

SYSTEM_USER_ID = UUID("00000000-0000-0000-0000-000000000000")


class RoutingService:
    """Service responsible for conditionally routing classified emails to downstream workflows."""

    def __init__(
        self,
        payment_upload_service: PaymentUploadService,
        dispute_service_client: DisputeServiceClient,
        audit_service: AuditService,
        invoice_repository: InvoiceRepository | None = None,
        case_repository: CollectionCaseRepository | None = None,
        promise_service: PaymentPromiseService | None = None,
    ) -> None:
        """Initializes the routing service.

        Args:
            payment_upload_service: AR payment upload processing workflow.
            dispute_service_client: Dispute service REST client.
            audit_service: Event auditing system.
            invoice_repository: Invoice lookup for promise routing.
            case_repository: Collection case lookup for promise routing.
            promise_service: Payment promise creation service.
        """
        self.payment_upload_service = payment_upload_service
        self.dispute_service_client = dispute_service_client
        self.audit_service = audit_service
        self.invoice_repository = invoice_repository
        self.case_repository = case_repository
        self.promise_service = promise_service

    def bind_transaction_context(
        self, db: AsyncSession, audit_service: AuditService
    ) -> None:
        """Rebinds payment upload and promise dependencies to an active database session."""
        payment_upload_repo = PaymentUploadRepository(db)
        trigger_service = PaymentMatchingTriggerService(
            payment_upload_repository=payment_upload_repo,
            audit_service=audit_service,
        )
        self.payment_upload_service = PaymentUploadService(
            payment_upload_repository=payment_upload_repo,
            matching_trigger_service=trigger_service,
            audit_service=audit_service,
        )
        self.audit_service = audit_service
        self.invoice_repository = InvoiceRepository(db)
        case_repo = CollectionCaseRepository(db)
        self.case_repository = case_repo
        activity_service = CollectionActivityService(CollectionActivityRepository(db))
        self.promise_service = PaymentPromiseService(
            promise_repo=PaymentPromiseRepository(db),
            case_repo=case_repo,
            activity_service=activity_service,
            audit_service=audit_service,
        )

    async def route_email(
        self,
        intake: EmailIntake,
        attachments: list[EmailAttachmentDTO] | None = None,
    ) -> None:
        """Routes a classified email intake based on its category and confidence.

        Args:
            intake: The persistent EmailIntake database model.
        """
        classification = intake.classification
        confidence = intake.confidence or 0.0

        logger.info(
            "Routing email: id=%s, message_id=%s, classification=%s, confidence=%s",
            intake.id,
            intake.message_id,
            classification,
            confidence,
        )

        # Rule 1: Confidence < 80 always goes to Manual Review Queue
        if confidence < 80.0:
            logger.info(
                "Email confidence %s < 80. Routing to Manual Review.", confidence
            )
            intake.routing_status = "MANUAL_REVIEW"
            metrics_manager.increment("manual_review_queue_total")
            metrics_manager.increment("low_confidence_classifications_total")
            await self.audit_service.log_event(
                action="EMAIL_LOW_CONFIDENCE",
                entity_type="EmailIntake",
                entity_id=intake.id,
                user_id=SYSTEM_USER_ID,
                metadata={
                    "classification": classification,
                    "confidence": confidence,
                    "reason": "CONFIDENCE_BELOW_THRESHOLD",
                },
            )
            return

        # Rule 2: ROUTING BY CLASSIFICATION CATEGORY
        if classification == "PAYMENT":
            await self._route_payment_email(
                intake, confidence, uploaded_by=SYSTEM_USER_ID
            )
        elif classification == "DISPUTE":
            await self._route_dispute_email(
                intake, confidence, attachments, user_id=SYSTEM_USER_ID
            )
        elif classification == "PROMISE":
            await self._route_promise_email(
                intake, confidence, performed_by=SYSTEM_USER_ID
            )
        else:  # OTHER
            metrics_manager.increment("other_emails_total")
            intake.routing_status = "MANUAL_REVIEW"
            metrics_manager.increment("manual_review_queue_total")
            logger.info("Email classified as OTHER. Routed to Manual Review Queue.")
            await self.audit_service.log_event(
                action="EMAIL_ROUTED_TO_OTHER_REVIEW",
                entity_type="EmailIntake",
                entity_id=intake.id,
                user_id=SYSTEM_USER_ID,
                metadata={"confidence": confidence},
            )

    async def route_email_manual(
        self,
        intake: EmailIntake,
        classification: Literal["PAYMENT", "DISPUTE", "PROMISE"],
        attachments: list[EmailAttachmentDTO] | None = None,
        *,
        user_id: UUID,
        promise_overrides: dict[str, Any] | None = None,
    ) -> None:
        """Routes a manual-review email, bypassing the confidence threshold gate.

        Args:
            intake: The persistent EmailIntake database model.
            classification: Associate-selected category (PAYMENT, DISPUTE, or PROMISE).
            attachments: PDF attachments re-fetched from Gmail for dispute routing.
            user_id: The associate's user ID for audit and upload attribution.
            promise_overrides: Optional invoice/date/amount overrides for PROMISE.
        """
        confidence = intake.confidence or 0.0
        logger.info(
            "Manual routing email: id=%s, message_id=%s, classification=%s",
            intake.id,
            intake.message_id,
            classification,
        )

        if classification == "PAYMENT":
            await self._route_payment_email(
                intake, confidence, uploaded_by=user_id, manual=True
            )
        elif classification == "DISPUTE":
            await self._route_dispute_email(
                intake, confidence, attachments, user_id=user_id, manual=True
            )
        else:
            await self._route_promise_email(
                intake,
                confidence,
                performed_by=user_id,
                manual=True,
                overrides=promise_overrides,
            )

    async def _route_payment_email(
        self,
        intake: EmailIntake,
        confidence: float,
        *,
        uploaded_by: UUID,
        manual: bool = False,
    ) -> None:
        """Routes a payment-classified email to the payment upload workflow."""
        metrics_manager.increment("payment_emails_total")
        try:
            file_name = f"EMAIL_{intake.message_id}"
            upload_record = await self.payment_upload_service.create_upload(
                raw_text=intake.raw_content or intake.email_body or "",
                file_name=file_name,
                uploaded_by=uploaded_by,
            )
            intake.payment_upload_id = upload_record.id
            if manual:
                intake.routing_status = "MANUAL_ROUTED"
            else:
                intake.routing_status = (
                    "LOW_CONFIDENCE_ROUTED" if confidence < 90.0 else "AUTO_ROUTED"
                )

            if not manual and confidence >= 80.0 and confidence < 90.0:
                metrics_manager.increment("low_confidence_classifications_total")
                await self.audit_service.log_event(
                    action="PAYMENT_LOW_CONFIDENCE",
                    entity_type="EmailIntake",
                    entity_id=intake.id,
                    user_id=uploaded_by,
                    metadata={"confidence": confidence},
                )

            logger.info(
                "Successfully routed PAYMENT email to Payment Upload ID: %s",
                upload_record.id,
            )
        except Exception as e:
            logger.error("Failed to process routed payment workflow: %s", str(e))
            intake.routing_status = "FAILED"
            intake.error_message = f"Payment routing failed: {str(e)}"
            metrics_manager.increment("classification_failures_total")
            raise e

    async def _route_dispute_email(
        self,
        intake: EmailIntake,
        confidence: float,
        attachments: list[EmailAttachmentDTO] | None = None,
        *,
        user_id: UUID = SYSTEM_USER_ID,
        manual: bool = False,
    ) -> None:
        """Routes a dispute-classified email to the Dispute Service."""
        metrics_manager.increment("dispute_emails_total")
        try:
            dto = EmailIntakeDTO(
                customer_email=intake.customer_email,
                email_subject=intake.email_subject,
                email_body=intake.email_body,
                message_id=intake.message_id,
                gmail_thread_id=intake.gmail_thread_id,
                rfc_message_id=intake.rfc_message_id,
                in_reply_to=intake.in_reply_to,
                references=intake.email_references,
                raw_content=intake.raw_content,
                received_at=datetime.now(UTC).isoformat(),
                attachments=attachments or [],
            )

            resp = await self.dispute_service_client.create_case(dto)
            case_id_str = resp.get("case_id")
            if case_id_str:
                intake.dispute_case_id = UUID(case_id_str)

            if manual:
                intake.routing_status = "MANUAL_ROUTED"
            else:
                intake.routing_status = (
                    "LOW_CONFIDENCE_ROUTED" if confidence < 90.0 else "AUTO_ROUTED"
                )

            if not manual and confidence >= 80.0 and confidence < 90.0:
                metrics_manager.increment("low_confidence_classifications_total")
                await self.audit_service.log_event(
                    action="DISPUTE_LOW_CONFIDENCE",
                    entity_type="EmailIntake",
                    entity_id=intake.id,
                    user_id=user_id,
                    metadata={"confidence": confidence},
                )

            logger.info(
                "Successfully routed DISPUTE email to Dispute Service Case ID: %s",
                case_id_str,
            )
        except Exception as e:
            logger.error("Failed to route dispute case: %s", str(e))
            intake.routing_status = "FAILED"
            intake.error_message = f"Dispute routing failed: {str(e)}"
            metrics_manager.increment("classification_failures_total")
            raise e

    async def _route_promise_email(
        self,
        intake: EmailIntake,
        confidence: float,
        *,
        performed_by: UUID,
        manual: bool = False,
        overrides: dict[str, Any] | None = None,
    ) -> None:
        """Routes a promise-classified email to payment promise creation."""
        metrics_manager.increment("promise_emails_total")

        if (
            self.invoice_repository is None
            or self.case_repository is None
            or self.promise_service is None
        ):
            logger.error("Promise routing dependencies are not bound.")
            intake.routing_status = "MANUAL_REVIEW"
            intake.error_message = "Promise routing dependencies unavailable."
            metrics_manager.increment("manual_review_queue_total")
            return

        extraction = dict(intake.extraction or {})
        if overrides:
            if overrides.get("invoice_number") is not None:
                extraction["invoice_number"] = overrides["invoice_number"]
            if overrides.get("promised_date") is not None:
                promised_date_override = overrides["promised_date"]
                extraction["promised_date"] = (
                    promised_date_override.isoformat()
                    if isinstance(promised_date_override, date)
                    else str(promised_date_override)
                )
            if "promised_amount" in overrides:
                extraction["promised_amount"] = overrides["promised_amount"]
            intake.extraction = extraction

        invoice_number_raw = extraction.get("invoice_number")
        promised_date_raw = extraction.get("promised_date")
        promised_amount_raw = extraction.get("promised_amount")

        if not invoice_number_raw or not promised_date_raw:
            reason = "Missing invoice_number or promised_date for PROMISE routing."
            logger.info("%s intake_id=%s", reason, intake.id)
            await self._fail_or_review_promise(intake, reason, performed_by, manual)
            return

        try:
            promised_date = (
                promised_date_raw
                if isinstance(promised_date_raw, date)
                else date.fromisoformat(str(promised_date_raw)[:10])
            )
        except (TypeError, ValueError):
            reason = f"Invalid promised_date value: {promised_date_raw}"
            logger.info("%s intake_id=%s", reason, intake.id)
            await self._fail_or_review_promise(intake, reason, performed_by, manual)
            return

        promised_amount: float | None = None
        if promised_amount_raw is not None and promised_amount_raw != "":
            try:
                promised_amount = float(promised_amount_raw)
            except (TypeError, ValueError):
                reason = f"Invalid promised_amount value: {promised_amount_raw}"
                logger.info("%s intake_id=%s", reason, intake.id)
                await self._fail_or_review_promise(intake, reason, performed_by, manual)
                return

        normalized_invoice = NormalizationService.normalize_invoice_number(
            str(invoice_number_raw)
        )
        invoice = await self.invoice_repository.get_by_number(normalized_invoice)
        if not invoice:
            reason = f"Invoice not found for number {normalized_invoice}."
            logger.info("%s intake_id=%s", reason, intake.id)
            await self._fail_or_review_promise(intake, reason, performed_by, manual)
            return

        collection_case = await self.case_repository.get_active_by_invoice_id(
            invoice.id
        )
        if not collection_case:
            reason = f"No active collection case for invoice {normalized_invoice}."
            logger.info("%s intake_id=%s", reason, intake.id)
            await self._fail_or_review_promise(intake, reason, performed_by, manual)
            return

        # collection_activities.performed_by FKs to auth.users — system UUID is not a user.
        # Auto email creates leave performer null; manual review uses the associate.
        promise_actor = performed_by if manual else None

        try:
            promise = await self.promise_service.create_promise(
                collection_case_id=collection_case.id,
                promised_amount=promised_amount,
                promised_date=promised_date,
                today=datetime.now().date(),
                performed_by=promise_actor,
                notes=(
                    f"Promise created from customer email for amount "
                    f"{promised_amount if promised_amount is not None else 'outstanding'} "
                    f"by date {promised_date} (email intake {intake.id})."
                ),
                source_metadata={
                    "source": "email_intake",
                    "email_intake_id": str(intake.id),
                    "manual": manual,
                },
            )
        except PromiseValidationException as e:
            reason = str(e)
            logger.info(
                "Promise validation failed for intake %s: %s", intake.id, reason
            )
            await self._fail_or_review_promise(intake, reason, performed_by, manual)
            return
        except Exception as e:
            logger.error("Failed to create promise from email: %s", str(e))
            if self.case_repository is not None:
                await self.case_repository.rollback()
            if manual:
                intake.routing_status = "FAILED"
                intake.error_message = f"Promise routing failed: {str(e)}"
                metrics_manager.increment("classification_failures_total")
                raise
            await self._send_promise_to_manual_review(
                intake, f"Promise creation failed: {e}", performed_by
            )
            return

        intake.payment_promise_id = promise.id
        intake.error_message = None
        if manual:
            intake.routing_status = "MANUAL_ROUTED"
        else:
            intake.routing_status = (
                "LOW_CONFIDENCE_ROUTED" if confidence < 90.0 else "AUTO_ROUTED"
            )

        await self.audit_service.log_event(
            action="EMAIL_ROUTED_TO_PROMISE",
            entity_type="EmailIntake",
            entity_id=intake.id,
            user_id=performed_by,
            metadata={
                "confidence": confidence,
                "payment_promise_id": str(promise.id),
                "collection_case_id": str(collection_case.id),
                "invoice_number": normalized_invoice,
                "promised_date": str(promised_date),
                "manual": manual,
            },
        )

        if not manual and confidence >= 80.0 and confidence < 90.0:
            metrics_manager.increment("low_confidence_classifications_total")

        logger.info(
            "Successfully routed PROMISE email to Payment Promise ID: %s",
            promise.id,
        )

    async def _fail_or_review_promise(
        self,
        intake: EmailIntake,
        reason: str,
        user_id: UUID,
        manual: bool,
    ) -> None:
        """On auto-route, queue for review; on manual route, raise for the associate."""
        if manual:
            raise BusinessException(reason, status_code=400)
        await self._send_promise_to_manual_review(intake, reason, user_id)

    async def _send_promise_to_manual_review(
        self,
        intake: EmailIntake,
        reason: str,
        user_id: UUID,
    ) -> None:
        """Marks a PROMISE email for manual review when auto-create cannot proceed."""
        intake.routing_status = "MANUAL_REVIEW"
        intake.error_message = reason
        metrics_manager.increment("manual_review_queue_total")
        await self.audit_service.log_event(
            action="EMAIL_PROMISE_MANUAL_REVIEW",
            entity_type="EmailIntake",
            entity_id=intake.id,
            user_id=user_id,
            metadata={"reason": reason, "extraction": intake.extraction},
        )
