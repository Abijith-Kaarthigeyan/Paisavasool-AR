from uuid import UUID

from src.background.tasks.payment_matching_tasks import process_payment_matching_task
from src.core.services.audit_service import AuditService
from src.data.repositories.payment_upload_repository import PaymentUploadRepository
from src.observability.logging.logger import logger

SYSTEM_USER_ID = UUID("00000000-0000-0000-0000-000000000000")


class PaymentMatchingTriggerService:
    """Service responsible for triggering the downstream Payment Matching agentic workflow asynchronously."""

    def __init__(
        self,
        payment_upload_repository: PaymentUploadRepository,
        audit_service: AuditService,
    ):
        self.payment_upload_repository = payment_upload_repository
        self.audit_service = audit_service

    async def trigger_matching_workflow(
        self,
        *,
        payment_upload_id: UUID,
        raw_text: str,
    ) -> None:
        """Triggers the payment matching workflow asynchronously using Celery."""
        logger.info(
            "Triggering Asynchronous Payment Matching Workflow for upload ID: %s",
            payment_upload_id,
        )

        task = process_payment_matching_task.delay(str(payment_upload_id))

        upload = await self.payment_upload_repository.get_by_id(payment_upload_id)
        user_id = upload.uploaded_by if upload else SYSTEM_USER_ID

        await self.audit_service.log_event(
            action="PAYMENT_MATCHING_TASK_QUEUED",
            entity_type="PaymentUpload",
            entity_id=payment_upload_id,
            user_id=user_id,
            metadata={"task_id": task.id},
        )

        logger.info(
            "PAYMENT_MATCHING_TASK_QUEUED: payment_upload_id=%s, task_id=%s",
            payment_upload_id,
            task.id,
        )
