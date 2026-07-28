from datetime import UTC, datetime
from uuid import UUID

from src.core.exceptions.business_exceptions import (
    ExtractionFailedException,
    PaymentUploadNotFoundException,
)
from src.core.services.audit_service import AuditService
from src.core.services.payment_matching_trigger_service import (
    PaymentMatchingTriggerService,
)
from src.core.services.pdf_extraction_service import PDFExtractionService
from src.data.models.postgres.payment_upload import PaymentUpload
from src.data.repositories.payment_match_repository import PaymentMatchRepository
from src.data.repositories.payment_repository import PaymentRepository
from src.data.repositories.payment_upload_repository import PaymentUploadRepository
from src.observability.logging.logger import logger
from src.schemas.payment_upload import (
    MatchAllocationResponse,
    PaymentMatchResultResponse,
)

SYSTEM_USER_ID = UUID("00000000-0000-0000-0000-000000000000")


class PaymentUploadService:
    """Service class for coordinating the payment document upload and matching trigger workflow."""

    def __init__(
        self,
        payment_upload_repository: PaymentUploadRepository,
        matching_trigger_service: PaymentMatchingTriggerService,
        audit_service: AuditService,
        payment_repository: PaymentRepository | None = None,
        payment_match_repository: PaymentMatchRepository | None = None,
    ):
        """Initializes the service with repository and dependency services.

        Args:
            payment_upload_repository: Repository for PaymentUpload persistence.
            matching_trigger_service: Service to trigger the matching workflow.
            audit_service: Service to log audit events.
            payment_repository: Repository for Payment lookups (match result).
            payment_match_repository: Repository for PaymentMatch lookups (match result).
        """
        self.payment_upload_repository = payment_upload_repository
        self.matching_trigger_service = matching_trigger_service
        self.audit_service = audit_service
        self.payment_repository = payment_repository
        self.payment_match_repository = payment_match_repository

    async def create_upload(
        self,
        *,
        raw_text: str,
        file_name: str | None = None,
        uploaded_by: UUID = SYSTEM_USER_ID,
    ) -> PaymentUpload:
        """Creates a payment upload record from raw text and triggers matching.

        Handles both manual PDF uploads and automatic email-based uploads.

        Args:
            raw_text: The plain text content representing the payment.
            file_name: The name of the file or message identifier.
            uploaded_by: UUID of the user/system performing the upload.

        Returns:
            The created PaymentUpload database entity.

        Raises:
            Exception: If any transaction, workflow, or database operation fails.
        """
        resolved_file_name = file_name or "unknown_upload"
        is_email = resolved_file_name.startswith("EMAIL_")

        logger.info(
            "Creating upload record: %s by user: %s (is_email=%s)",
            resolved_file_name,
            uploaded_by,
            is_email,
        )

        # 1. Persist Payment Upload Record in UPLOADED status
        payment_upload = await self.payment_upload_repository.create_payment_upload(
            file_name=resolved_file_name,
            raw_text=raw_text,
            uploaded_by=uploaded_by,
        )

        # 2. Create Audit Log: PAYMENT_UPLOAD_CREATED or PAYMENT_EMAIL_QUALIFIED
        created_action = (
            "PAYMENT_EMAIL_QUALIFIED" if is_email else "PAYMENT_UPLOAD_CREATED"
        )
        await self.audit_service.log_event(
            action=created_action,
            entity_type="PaymentUpload",
            entity_id=payment_upload.id,
            user_id=uploaded_by,
            metadata={"file_name": resolved_file_name},
        )

        # 3. Update Processing Status to PROCESSING
        payment_upload.status = "PROCESSING"
        payment_upload.processing_started_at = datetime.now(UTC)
        await self.payment_upload_repository.update_payment_upload(payment_upload)

        # 4. Create Audit Log: PATENT_UPLOAD_PROCESSING
        await self.audit_service.log_event(
            action="PAYMENT_UPLOAD_PROCESSING",
            entity_type="PaymentUpload",
            entity_id=payment_upload.id,
            user_id=uploaded_by,
        )

        # 5. Trigger Payment Matching Workflow
        try:
            await self.matching_trigger_service.trigger_matching_workflow(
                payment_upload_id=payment_upload.id,
                raw_text=raw_text,
            )
        except Exception as e:
            logger.error(
                "Failed to trigger payment matching workflow for upload ID %s: %s",
                payment_upload.id,
                str(e),
            )
            # Log event in case of failure before raising
            await self.audit_service.log_event(
                action="PAYMENT_UPLOAD_FAILED",
                entity_type="PaymentUpload",
                entity_id=payment_upload.id,
                user_id=uploaded_by,
                metadata={"error": str(e)},
            )
            raise e

        # 6. Create Audit Log: PATENT_MATCHING_TRIGGERED or PATENT_EMAIL_PROCESSED
        completed_action = (
            "PAYMENT_EMAIL_PROCESSED" if is_email else "PAYMENT_MATCHING_TRIGGERED"
        )
        await self.audit_service.log_event(
            action=completed_action,
            entity_type="PaymentUpload",
            entity_id=payment_upload.id,
            user_id=uploaded_by,
        )

        logger.info(
            "Successfully ingested payment upload %s. Handed off to matching workflow.",
            payment_upload.id,
        )
        return payment_upload

    async def process_payment_upload(
        self,
        *,
        file_name: str,
        pdf_bytes: bytes | None = None,
        raw_text: str | None = None,
        uploaded_by: UUID,
    ) -> PaymentUpload:
        """Processes a payment PDF upload.

        Extracts raw text (unless pre-extracted), and hands off to create_upload.

        Args:
            file_name: The name of the uploaded PDF file.
            pdf_bytes: Raw binary content of the PDF (optional if raw_text provided).
            raw_text: Pre-extracted plain text to skip pdfplumber (unified upload gateway).
            uploaded_by: UUID of the user performing the upload.

        Returns:
            The created PaymentUpload database entity.

        Raises:
            ExtractionFailedException: If text extraction from the PDF fails.
            ValueError: If neither pdf_bytes nor raw_text is provided.
            Exception: If any transaction or database operation fails (forcing a rollback).
        """
        logger.info("Processing payment upload: %s by user: %s", file_name, uploaded_by)

        if raw_text is not None:
            resolved_text = raw_text
        elif pdf_bytes is not None:
            try:
                resolved_text = PDFExtractionService.extract_text(pdf_bytes)
                if not resolved_text:
                    raise ExtractionFailedException(
                        "PDF extraction returned empty text."
                    )
            except Exception as e:
                logger.error(
                    "Text extraction failed for file %s: %s", file_name, str(e)
                )
                if isinstance(e, ExtractionFailedException):
                    raise e
                raise ExtractionFailedException(
                    f"Failed to extract text from PDF: {str(e)}"
                ) from e
        else:
            raise ValueError("Either pdf_bytes or raw_text must be provided.")

        return await self.create_upload(
            raw_text=resolved_text,
            file_name=file_name,
            uploaded_by=uploaded_by,
        )

    async def get_upload_by_id(self, upload_id: UUID) -> PaymentUpload:
        upload = await self.payment_upload_repository.get_by_id(upload_id)
        if not upload:
            raise PaymentUploadNotFoundException(
                f"Payment upload with ID {upload_id} not found."
            )
        return upload

    async def get_match_result(
        self, upload_id: UUID
    ) -> PaymentMatchResultResponse | None:
        """Builds the payment + allocation payload for an upload, if a payment exists.

        Args:
            upload_id: The UUID of the payment upload.

        Returns:
            PaymentMatchResultResponse when a linked payment exists, otherwise None.
        """
        if not self.payment_repository or not self.payment_match_repository:
            return None

        payment = await self.payment_repository.get_by_upload_id(upload_id)
        if not payment:
            return None

        matches = await self.payment_match_repository.get_matches_by_payment_id(
            payment.id
        )

        allocations: list[MatchAllocationResponse] = []
        allocated_amount = 0.0
        for match in matches:
            invoice = match.invoice
            invoice_number = (
                invoice.invoice_number if invoice is not None else str(match.invoice_id)
            )
            amount = float(match.matched_amount)
            allocated_amount += amount
            allocations.append(
                MatchAllocationResponse(
                    invoice_id=match.invoice_id,
                    invoice_number=invoice_number,
                    allocated_amount=amount,
                    match_type=match.match_type,
                    confidence_score=float(match.confidence_score),
                )
            )

        payment_amount = float(payment.payment_amount)
        credit_amount = round(payment_amount - allocated_amount, 2)
        if credit_amount <= 0.01:
            credit_amount = None

        return PaymentMatchResultResponse(
            payment_id=payment.id,
            customer_name=payment.customer_name_original,
            payment_reference=payment.payment_reference,
            payment_amount=payment_amount,
            payment_date=payment.payment_date,
            currency=payment.currency,
            payment_status=payment.status,
            allocated_amount=round(allocated_amount, 2),
            credit_amount=credit_amount,
            allocations=allocations,
        )

    async def list_uploads(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        status: str | None = None,
        search: str | None = None,
        uploaded_by: UUID | None = None,
    ) -> list[PaymentUpload]:
        return await self.payment_upload_repository.list_all(
            limit=limit,
            offset=offset,
            status=status,
            search=search,
            uploaded_by=uploaded_by,
        )

    async def list_upload_filter_options(self) -> dict[str, list[str]]:
        uploaders = await self.payment_upload_repository.list_distinct_uploaders()
        return {"uploaders": uploaders}

    async def get_upload_status(self, upload_id: UUID) -> dict:
        upload = await self.get_upload_by_id(upload_id)
        return {
            "upload_id": upload.id,
            "status": upload.status,
            "error_message": upload.error_message,
        }
