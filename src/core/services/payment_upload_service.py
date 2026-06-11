from datetime import UTC, datetime
from uuid import UUID

from src.core.exceptions.business_exceptions import ExtractionFailedException
from src.core.services.audit_service import AuditService
from src.core.services.payment_matching_trigger_service import (
    PaymentMatchingTriggerService,
)
from src.core.services.pdf_extraction_service import PDFExtractionService
from src.data.models.postgres.payment_upload import PaymentUpload
from src.data.repositories.payment_upload_repository import PaymentUploadRepository
from src.observability.logging.logger import logger


class PaymentUploadService:
    """Service class for coordinating the payment document upload and matching trigger workflow."""

    def __init__(
        self,
        payment_upload_repository: PaymentUploadRepository,
        matching_trigger_service: PaymentMatchingTriggerService,
        audit_service: AuditService,
    ):
        """Initializes the service with repository and dependency services.

        Args:
            payment_upload_repository: Repository for PaymentUpload persistence.
            matching_trigger_service: Service to trigger the matching workflow.
            audit_service: Service to log audit events.
        """
        self.payment_upload_repository = payment_upload_repository
        self.matching_trigger_service = matching_trigger_service
        self.audit_service = audit_service

    async def process_payment_upload(
        self,
        *,
        file_name: str,
        pdf_bytes: bytes,
        uploaded_by: UUID,
    ) -> PaymentUpload:
        """Processes a payment PDF upload.

        Extracts raw text, persists the upload record, logs audit trails, updates
        status to PROCESSING, and hands off the data to the Payment Matching Workflow.

        Args:
            file_name: The name of the uploaded PDF file.
            pdf_bytes: Raw binary content of the PDF.
            uploaded_by: UUID of the user performing the upload.

        Returns:
            The created PaymentUpload database entity.

        Raises:
            ExtractionFailedException: If text extraction from the PDF fails.
            Exception: If any transaction or database operation fails (forcing a rollback).
        """
        logger.info("Processing payment upload: %s by user: %s", file_name, uploaded_by)

        # 1. Extract text from PDF
        try:
            raw_text = PDFExtractionService.extract_text(pdf_bytes)
            if not raw_text:
                raise ExtractionFailedException("PDF extraction returned empty text.")
        except Exception as e:
            logger.error("Text extraction failed for file %s: %s", file_name, str(e))
            if isinstance(e, ExtractionFailedException):
                raise e
            raise ExtractionFailedException(
                f"Failed to extract text from PDF: {str(e)}"
            ) from e

        # 2. Persist Payment Upload Record in UPLOADED status
        payment_upload = await self.payment_upload_repository.create_payment_upload(
            file_name=file_name,
            raw_text=raw_text,
            uploaded_by=uploaded_by,
        )

        # 3. Create Audit Log: PAYMENT_UPLOAD_CREATED
        await self.audit_service.log_event(
            action="PAYMENT_UPLOAD_CREATED",
            entity_type="PaymentUpload",
            entity_id=payment_upload.id,
            user_id=uploaded_by,
            metadata={"file_name": file_name},
        )

        # 4. Update Processing Status to PROCESSING
        payment_upload.status = "PROCESSING"
        payment_upload.processing_started_at = datetime.now(UTC)
        await self.payment_upload_repository.update_payment_upload(payment_upload)

        # 5. Create Audit Log: PAYMENT_UPLOAD_PROCESSING
        await self.audit_service.log_event(
            action="PAYMENT_UPLOAD_PROCESSING",
            entity_type="PaymentUpload",
            entity_id=payment_upload.id,
            user_id=uploaded_by,
        )

        # 6. Trigger Payment Matching Workflow
        try:
            await self.matching_trigger_service.trigger_matching_workflow(
                payment_upload_id=payment_upload.id,
                raw_text=raw_text,
                db=self.payment_upload_repository.db,
            )
        except Exception as e:
            logger.error(
                "Failed to trigger payment matching workflow for upload ID %s: %s",
                payment_upload.id,
                str(e),
            )
            # Log event in case of failure before raising
            # Note: Because the request-scoped transaction will rollback, this event
            # won't persist in the main transaction, which is correct according to the
            # "succeed or fail together" rule.
            await self.audit_service.log_event(
                action="PAYMENT_UPLOAD_FAILED",
                entity_type="PaymentUpload",
                entity_id=payment_upload.id,
                user_id=uploaded_by,
                metadata={"error": str(e)},
            )
            raise e

        # 7. Create Audit Log: PAYMENT_MATCHING_TRIGGERED
        await self.audit_service.log_event(
            action="PAYMENT_MATCHING_TRIGGERED",
            entity_type="PaymentUpload",
            entity_id=payment_upload.id,
            user_id=uploaded_by,
        )

        logger.info(
            "Successfully ingested payment upload %s. Handed off to matching workflow.",
            payment_upload.id,
        )
        return payment_upload
