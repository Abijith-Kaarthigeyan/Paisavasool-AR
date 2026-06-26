from datetime import UTC, datetime
from uuid import UUID

from celery import Task

from src.core.services.audit_service import AuditService
from src.core.services.routing_service import SYSTEM_USER_ID
from src.data.clients.postgres_client import AsyncSessionLocal
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.email_intake_repository import EmailIntakeRepository
from src.handlers.http_clients.dispute_service.dispute_service_client import (
    DisputeServiceClient,
)
from src.infrastructure.celery.celery_app import celery_app
from src.observability.logging.logger import logger
from src.observability.metrics import metrics_manager
from src.schemas.email_intake import EmailIntakeDTO


@celery_app.task(  # type: ignore[untyped-decorator]
    bind=True,
    max_retries=5,
    default_retry_delay=60,
    task_acks_late=True,
)
def retry_dispute_case_creation_task(self: Task, intake_id_str: str) -> None:
    """Celery task that retries failed dispute service case creations using exponential backoff.

    Args:
        intake_id_str: The UUID string of the EmailIntake record.
    """
    logger.info(
        "Starting retry of dispute case creation for intake ID: %s (attempt %d)",
        intake_id_str,
        self.request.retries,
    )
    intake_id = UUID(intake_id_str)

    # We run in an async wrapper since Celery tasks are synchronous functions under standard configuration,
    # but we can resolve the database call inside a loop or run it via async event loop.
    import asyncio

    async def run_retry() -> None:
        async with AsyncSessionLocal() as db:
            intake_repo = EmailIntakeRepository(db)
            audit_service = AuditService(AuditRepository(db))
            client = DisputeServiceClient()

            intake = await intake_repo.get_by_id(intake_id)
            if not intake:
                logger.error(
                    "EmailIntake record %s not found in database during retry. Aborting.",
                    intake_id_str,
                )
                return

            if (
                intake.routing_status == "AUTO_ROUTED"
                or intake.routing_status == "LOW_CONFIDENCE_ROUTED"
            ):
                logger.info(
                    "EmailIntake %s is already successfully routed. Skipping retry.",
                    intake_id_str,
                )
                return

            try:
                # Build Dispute Intake DTO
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
                    attachments=[],
                )

                # POST case to Dispute Service
                resp = await client.create_case(dto)
                case_id_str = resp.get("case_id")
                if case_id_str:
                    intake.dispute_case_id = UUID(case_id_str)

                # Update routing status based on confidence score bands
                confidence = intake.confidence or 0.0
                intake.routing_status = (
                    "LOW_CONFIDENCE_ROUTED" if confidence < 90.0 else "AUTO_ROUTED"
                )
                intake.error_message = None

                await intake_repo.update_intake(intake)

                # Log event
                await audit_service.log_event(
                    action="EMAIL_RETRY_ROUTING_COMPLETED",
                    entity_type="EmailIntake",
                    entity_id=intake.id,
                    user_id=SYSTEM_USER_ID,
                    metadata={"case_id": case_id_str, "attempt": self.request.retries},
                )
                await db.commit()
                logger.info(
                    "Successfully resolved dispute retry for intake %s", intake_id_str
                )

            except Exception as e:
                await db.rollback()
                logger.warning(
                    "Attempt %d failed to create dispute case for intake %s: %s",
                    self.request.retries,
                    intake_id_str,
                    str(e),
                )

                # Check retry parameters
                if self.request.retries >= self.max_retries:
                    logger.error(
                        "Max retries exceeded for email intake dispute routing: %s",
                        intake_id_str,
                    )
                    metrics_manager.increment("classification_failures_total")
                    # Save error message to DB
                    async with AsyncSessionLocal() as fail_db:
                        fail_repo = EmailIntakeRepository(fail_db)
                        fail_intake = await fail_repo.get_by_id(intake_id)
                        if fail_intake:
                            fail_intake.error_message = (
                                f"Routing retry failed after max attempts: {str(e)}"
                            )
                            await fail_repo.update_intake(fail_intake)
                            await fail_db.commit()
                    return

                # Calculate exponential backoff: 60, 120, 240, 480, 960 seconds
                countdown = 60 * (2**self.request.retries)
                raise self.retry(exc=e, countdown=countdown) from e

    # Run the async loop synchronously
    loop = asyncio.get_event_loop()
    if loop.is_running():
        # If event loop is already running (e.g. inside tests or dev server), schedule task
        future = asyncio.ensure_future(run_retry())
        # Wait for completion using a loop poll or similar if synchronous return is required
        # But in celery thread pools, the loop is not running, so else block is executed.
        import time

        while not future.done():
            time.sleep(0.05)
        # Raise exceptions to Celery if failed
        exc = future.exception()
        if exc:
            raise exc
    else:
        loop.run_until_complete(run_retry())
