from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.services.audit_service import AuditService
from src.core.services.payment_matching_trigger_service import (
    PaymentMatchingTriggerService,
)
from src.core.services.payment_upload_service import PaymentUploadService
from src.data.models.postgres.email_intake import EmailIntake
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
    ) -> None:
        """Initializes the routing service.

        Args:
            payment_upload_service: AR payment upload processing workflow.
            dispute_service_client: Dispute service REST client.
            audit_service: Event auditing system.
        """
        self.payment_upload_service = payment_upload_service
        self.dispute_service_client = dispute_service_client
        self.audit_service = audit_service

    def bind_transaction_context(
        self, db: AsyncSession, audit_service: AuditService
    ) -> None:
        """Rebinds payment upload dependencies to an active database session."""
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
        classification: Literal["PAYMENT", "DISPUTE"],
        attachments: list[EmailAttachmentDTO] | None = None,
        *,
        user_id: UUID,
    ) -> None:
        """Routes a manual-review email, bypassing the confidence threshold gate.

        Args:
            intake: The persistent EmailIntake database model.
            classification: Associate-selected category (PAYMENT or DISPUTE).
            attachments: PDF attachments re-fetched from Gmail for dispute routing.
            user_id: The associate's user ID for audit and upload attribution.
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
        else:
            await self._route_dispute_email(
                intake, confidence, attachments, user_id=user_id, manual=True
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
