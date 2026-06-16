import asyncio
import time
from collections.abc import Coroutine
from typing import Any
from uuid import UUID

import redis
from celery import Task

from src.config.settings import settings

# Workflow and state
from src.control.agents.orchestrator_agent import (
    PaymentMatchingState,
    PaymentMatchingWorkflow,
)
from src.core.services.audit_service import AuditService
from src.core.services.auto_approval_service import AutoApprovalService
from src.core.services.candidate_search_service import CandidateSearchService
from src.core.services.confidence_service import ConfidenceService
from src.core.services.fuzzy_matching_service import FuzzyMatchingService
from src.core.services.invoice_domain_service import InvoiceDomainService
from src.core.services.matching_service import MatchingService

# Services
from src.core.services.payment_creation_service import PaymentCreationService
from src.core.services.review_service import PaymentReviewService
from src.core.services.settlement_service import SettlementService

# Database clients
from src.data.clients.postgres_client import AsyncSessionLocal
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.customer_alias_repository import CustomerAliasRepository
from src.data.repositories.customer_credit_repository import CustomerCreditRepository
from src.data.repositories.customer_repository import CustomerRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.matching_decision_repository import (
    MatchingDecisionRepository,
)
from src.data.repositories.payment_match_repository import PaymentMatchRepository
from src.data.repositories.payment_repository import PaymentRepository
from src.data.repositories.payment_review_queue_repository import (
    PaymentReviewQueueRepository,
)

# Repositories
from src.data.repositories.payment_upload_repository import PaymentUploadRepository
from src.infrastructure.celery.celery_app import celery_app
from src.observability.logging.logger import logger


async def run_matching_workflow_async(payment_upload_id: UUID) -> None:
    """Invokes the existing Payment Matching workflow inside a worker-scoped transaction boundary."""
    async with AsyncSessionLocal() as db:
        try:
            # 1. Load PaymentUpload from database
            payment_upload_repo = PaymentUploadRepository(db)
            payment_upload = await payment_upload_repo.get_by_id(payment_upload_id)
            if not payment_upload:
                raise ValueError(
                    f"PaymentUpload with ID {payment_upload_id} not found."
                )

            # 2. Idempotency Check: check current status
            if payment_upload.status in ("MATCHED", "REVIEW_REQUIRED"):
                logger.info(
                    "PaymentUpload %s is already processed (status: %s). Skipping execution.",
                    payment_upload_id,
                    payment_upload.status,
                )
                return

            if payment_upload.status != "PROCESSING":
                logger.info(
                    "PaymentUpload %s is not in PROCESSING status (status: %s). Skipping execution.",
                    payment_upload_id,
                    payment_upload.status,
                )
                return

            raw_text = payment_upload.raw_text

            # 3. Initialize Repositories (Reusing existing components)
            payment_repo = PaymentRepository(db)
            payment_match_repo = PaymentMatchRepository(db)
            customer_credit_repo = CustomerCreditRepository(db)
            matching_decision_repo = MatchingDecisionRepository(db)
            customer_repo = CustomerRepository(db)
            customer_alias_repo = CustomerAliasRepository(db)
            invoice_repo = InvoiceRepository(db)
            payment_review_repo = PaymentReviewQueueRepository(db)
            audit_repo = AuditRepository(db)

            # 4. Initialize Services (Reusing existing components)
            payment_creation_service = PaymentCreationService(payment_repo)
            matching_service = MatchingService(
                invoice_repo, customer_repo, customer_alias_repo
            )
            candidate_search_service = CandidateSearchService(
                invoice_repo, customer_repo
            )
            fuzzy_matching_service = FuzzyMatchingService()
            confidence_service = ConfidenceService()
            auto_approval_service = AutoApprovalService(matching_decision_repo)
            invoice_domain_service = InvoiceDomainService(invoice_repo)
            audit_service = AuditService(audit_repo)
            settlement_service = SettlementService(
                db=db,
                payment_repository=payment_repo,
                invoice_repository=invoice_repo,
                payment_match_repository=payment_match_repo,
                customer_credit_repository=customer_credit_repo,
                matching_decision_repository=matching_decision_repo,
                invoice_domain_service=invoice_domain_service,
                audit_service=audit_service,
            )
            review_service = PaymentReviewService(
                payment_review_repository=payment_review_repo,
                payment_repository=payment_repo,
                payment_upload_repository=payment_upload_repo,
                settlement_service=settlement_service,
                audit_service=audit_service,
            )

            # 5. Compile and invoke Workflow
            workflow = PaymentMatchingWorkflow(
                payment_upload_repository=payment_upload_repo,
                payment_creation_service=payment_creation_service,
                matching_service=matching_service,
                candidate_search_service=candidate_search_service,
                fuzzy_matching_service=fuzzy_matching_service,
                confidence_service=confidence_service,
                auto_approval_service=auto_approval_service,
                review_service=review_service,
                settlement_service=settlement_service,
            )

            initial_state = PaymentMatchingState(
                payment_upload_id=payment_upload_id,
                raw_text=raw_text,
            )

            logger.info(
                "Executing StateGraph compilation run in Celery Worker for upload: %s",
                payment_upload_id,
            )
            final_state_dict = await workflow.graph.ainvoke(initial_state.model_dump())  # type: ignore[attr-defined]
            final_state = PaymentMatchingState(**final_state_dict)

            if final_state.payment_status == "FAILED" and final_state.error_message:
                raise Exception(
                    f"Payment matching workflow failed: {final_state.error_message}"
                )

            # 6. Worker execution scope becomes the transaction boundary
            await db.commit()
            logger.info(
                "Celery task workflow finished and transaction committed successfully for upload ID %s. Status: %s.",
                payment_upload_id,
                final_state.payment_status,
            )
        except Exception as e:
            await db.rollback()
            raise e
        finally:
            from src.data.clients.postgres_client import engine

            await engine.dispose()


async def handle_task_failure_async(payment_upload_id: UUID, error_msg: str) -> None:
    """Updates status to FAILED and logs PAYMENT_MATCHING_FAILED audit event after retries exhaust."""
    async with AsyncSessionLocal() as db:
        try:
            payment_upload_repo = PaymentUploadRepository(db)
            audit_repo = AuditRepository(db)
            audit_service = AuditService(audit_repo)

            payment_upload = await payment_upload_repo.get_by_id(payment_upload_id)
            if payment_upload:
                payment_upload.status = "FAILED"
                payment_upload.error_message = error_msg
                await payment_upload_repo.update_payment_upload(payment_upload)

                # Log PAYMENT_MATCHING_FAILED event
                await audit_service.log_event(
                    action="PAYMENT_MATCHING_FAILED",
                    entity_type="PaymentUpload",
                    entity_id=payment_upload_id,
                    user_id=payment_upload.uploaded_by,
                    metadata={"error": error_msg},
                )
            await db.commit()
        except Exception as e:
            await db.rollback()
            logger.error(
                "Failed to record task failure state for payment upload %s: %s",
                payment_upload_id,
                e,
            )
            raise e
        finally:
            from src.data.clients.postgres_client import engine

            await engine.dispose()


def _run_async(coro: Coroutine[Any, Any, Any]) -> Any:
    """Runs an async coroutine synchronously, supporting running event loops (e.g. in tests) and standard execution."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor() as executor:
            future = executor.submit(asyncio.run, coro)
            return future.result()
    else:
        return asyncio.run(coro)


@celery_app.task(  # type: ignore[untyped-decorator]
    bind=True,
    name="src.background.tasks.payment_matching_tasks.process_payment_matching_task",
    max_retries=2,
    acks_late=True,
    queue="payment_matching",
)
def process_payment_matching_task(self: Task, payment_upload_id: str) -> None:
    """Celery task entrypoint for processing payment matching asynchronously."""
    upload_uuid = (
        UUID(payment_upload_id)
        if isinstance(payment_upload_id, str)
        else payment_upload_id
    )

    # CONCURRENCY RULE: Redis distributed lock
    lock_key = f"payment_matching:{upload_uuid}"
    r = redis.Redis.from_url(settings.REDIS_URL)

    # TTL: 30 minutes (1800 seconds)
    acquired = r.set(lock_key, "locked", nx=True, ex=1800)
    if not acquired:
        logger.info(
            "Lock already exists for payment_upload_id %s. Skipping execution.",
            upload_uuid,
        )
        return

    start_time = time.time()
    retry_count = self.request.retries

    # Log task started
    logger.info(
        "PAYMENT_MATCHING_TASK_STARTED: payment_upload_id=%s, task_id=%s, retry_count=%d",
        upload_uuid,
        self.request.id,
        retry_count,
    )

    try:
        # ASYNC EXECUTION RULE: Run the async workflow using the loop-safe helper
        _run_async(run_matching_workflow_async(upload_uuid))

        execution_time_ms = int((time.time() - start_time) * 1000)
        logger.info(
            "PAYMENT_MATCHING_TASK_COMPLETED: payment_upload_id=%s, task_id=%s, execution_time_ms=%d, retry_count=%d",
            upload_uuid,
            self.request.id,
            execution_time_ms,
            retry_count,
        )
    except Exception as e:
        execution_time_ms = int((time.time() - start_time) * 1000)
        if retry_count < self.max_retries:
            logger.warning(
                "PAYMENT_MATCHING_TASK_RETRY: payment_upload_id=%s, task_id=%s, execution_time_ms=%d, retry_count=%d, error=%s",
                upload_uuid,
                self.request.id,
                execution_time_ms,
                retry_count,
                str(e),
            )
            # Release lock before retry so that the retried task can acquire it
            r.delete(lock_key)
            # Exponential backoff countdown
            raise self.retry(exc=e, countdown=2**retry_count) from e
        else:
            # Final retry exhaustion
            logger.error(
                "PAYMENT_MATCHING_TASK_FAILED: payment_upload_id=%s, task_id=%s, execution_time_ms=%d, retry_count=%d, error=%s",
                upload_uuid,
                self.request.id,
                execution_time_ms,
                retry_count,
                str(e),
            )
            _run_async(handle_task_failure_async(upload_uuid, str(e)))
            raise e
    finally:
        # Always release lock after successful completion or final failure
        r.delete(lock_key)


async def requeue_stuck_payment_uploads(older_than_minutes: int = 30) -> int:
    """Finds stuck payment uploads in PROCESSING status and requeues them."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from src.data.models.postgres.payment_upload import PaymentUpload

    cutoff_time = datetime.now(UTC) - timedelta(minutes=older_than_minutes)

    async with AsyncSessionLocal() as db:
        query = select(PaymentUpload).where(
            PaymentUpload.status == "PROCESSING",
            PaymentUpload.processing_started_at <= cutoff_time,
            PaymentUpload.is_deleted.is_(False),
        )
        result = await db.execute(query)
        stuck_uploads = result.scalars().all()

        count = 0
        for upload in stuck_uploads:
            logger.info(
                "Re-queueing stuck payment upload ID: %s (started at: %s)",
                upload.id,
                upload.processing_started_at,
            )
            process_payment_matching_task.delay(str(upload.id))
            count += 1

        return count
