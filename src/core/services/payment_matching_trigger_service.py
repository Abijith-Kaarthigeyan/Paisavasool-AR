from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.background.tasks.payment_matching_tasks import process_payment_matching_task
from src.core.services.audit_service import AuditService
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.payment_upload_repository import PaymentUploadRepository
from src.observability.logging.logger import logger

SYSTEM_USER_ID = UUID("00000000-0000-0000-0000-000000000000")


class PaymentMatchingTriggerService:
    """Service responsible for triggering the downstream Payment Matching agentic workflow asynchronously."""

    async def trigger_matching_workflow(
        self,
        *,
        payment_upload_id: UUID,
        raw_text: str,
        db: AsyncSession,
    ) -> None:
        """Triggers the payment matching workflow asynchronously using Celery.

        Service responsibility is now to:
        1. Create Celery Job (route to payment_matching queue)
        2. Log Audit Event
        3. Return Immediately

        Args:
            payment_upload_id: The UUID of the payment upload.
            raw_text: The extracted raw text from the payment PDF.
            db: The async database session.
        """
        logger.info(
            "Triggering Asynchronous Payment Matching Workflow for upload ID: %s",
            payment_upload_id,
        )

        # 1. Create Celery Job
        # process_payment_matching_task will be executed in background by Celery worker.
        # It takes payment_upload_id payload as required by rules.
        task = process_payment_matching_task.delay(str(payment_upload_id))

        # 2. Log Audit Event
        upload_repo = PaymentUploadRepository(db)
        upload = await upload_repo.get_by_id(payment_upload_id)
        user_id = upload.uploaded_by if upload else SYSTEM_USER_ID

        audit_repo = AuditRepository(db)
        audit_service = AuditService(audit_repo)

        await audit_service.log_event(
            action="PAYMENT_MATCHING_TASK_QUEUED",
            entity_type="PaymentUpload",
            entity_id=payment_upload_id,
            user_id=user_id,
            metadata={"task_id": task.id},
        )

        # Log structure message for observability
        logger.info(
            "PAYMENT_MATCHING_TASK_QUEUED: payment_upload_id=%s, task_id=%s",
            payment_upload_id,
            task.id,
        )
