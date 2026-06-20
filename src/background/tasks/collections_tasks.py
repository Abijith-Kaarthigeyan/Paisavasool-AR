import asyncio
import json
from collections.abc import Coroutine
from datetime import date, datetime
from typing import Any

from celery import Task

from src.infrastructure.celery.celery_app import celery_app
from src.observability.logging.logger import logger


def _run_async(coro: Coroutine[Any, Any, Any]) -> Any:
    """Runs an async coroutine synchronously, supporting running event loops safely."""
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


async def run_daily_aging_async(
    execution_id: str, today_str: str | None = None
) -> None:
    """Invokes daily aging calculations and snapshotting inside database session."""
    from src.core.services.audit_service import AuditService
    from src.core.services.collection_activity_service import CollectionActivityService
    from src.core.services.collection_case_service import CollectionCaseService
    from src.core.services.daily_aging_scheduler import DailyAgingScheduler
    from src.core.services.escalation_service import EscalationService
    from src.core.services.reminder_service import ReminderService
    from src.data.clients.postgres_client import AsyncSessionLocal
    from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
    from src.data.repositories.audit_repository import AuditRepository
    from src.data.repositories.collection_activity_repository import (
        CollectionActivityRepository,
    )
    from src.data.repositories.collection_case_repository import (
        CollectionCaseRepository,
    )
    from src.data.repositories.payment_promise_repository import (
        PaymentPromiseRepository,
    )
    from src.data.repositories.reminder_history_repository import (
        ReminderHistoryRepository,
    )
    from src.data.repositories.reminder_template_repository import (
        ReminderTemplateRepository,
    )
    from src.data.repositories.user_repository import UserRepository

    today = date.fromisoformat(today_str) if today_str else date.today()

    async with AsyncSessionLocal() as db:
        try:
            case_repo = CollectionCaseRepository(db)
            promise_repo = PaymentPromiseRepository(db)
            snapshot_repo = AgingSnapshotRepository(db)
            user_repo = UserRepository(db)
            activity_repo = CollectionActivityRepository(db)
            template_repo = ReminderTemplateRepository(db)
            history_repo = ReminderHistoryRepository(db)
            audit_repo = AuditRepository(db)

            activity_service = CollectionActivityService(activity_repo)
            audit_service = AuditService(audit_repo)
            reminder_service = ReminderService(
                case_repo=case_repo,
                template_repo=template_repo,
                history_repo=history_repo,
                activity_service=activity_service,
                audit_service=audit_service,
            )
            escalation_service = EscalationService(
                case_repo=case_repo,
                user_repo=user_repo,
                activity_service=activity_service,
                audit_service=audit_service,
            )
            case_service = CollectionCaseService(
                case_repo=case_repo,
                user_repo=user_repo,
                activity_service=activity_service,
                reminder_service=reminder_service,
                audit_service=audit_service,
            )

            scheduler = DailyAgingScheduler(
                db=db,
                case_repo=case_repo,
                promise_repo=promise_repo,
                snapshot_repo=snapshot_repo,
                case_service=case_service,
                activity_service=activity_service,
                reminder_service=reminder_service,
                escalation_service=escalation_service,
                audit_service=audit_service,
            )

            processed = await scheduler.run_daily_aging(today)
            await db.commit()

            logger.info(
                json.dumps(
                    {
                        "task_name": "run_daily_aging",
                        "execution_id": execution_id,
                        "event_type": "AGING_CALCULATION",
                        "status": "SUCCESS",
                        "processed_count": processed,
                    }
                )
            )
        except Exception as e:
            await db.rollback()
            logger.error(
                json.dumps(
                    {
                        "task_name": "run_daily_aging",
                        "execution_id": execution_id,
                        "event_type": "AGING_CALCULATION",
                        "status": "FAILED",
                        "error": str(e),
                    }
                )
            )
            raise e
        finally:
            from src.data.clients.postgres_client import engine

            await engine.dispose()


async def monitor_collection_cases_async(
    execution_id: str, today_str: str | None = None
) -> None:
    """Invokes collection cases promise tracking, escalation rules, and closure checks."""
    from src.core.services.audit_service import AuditService
    from src.core.services.collection_activity_service import CollectionActivityService
    from src.core.services.collection_case_service import CollectionCaseService
    from src.core.services.daily_aging_scheduler import DailyAgingScheduler
    from src.core.services.escalation_service import EscalationService
    from src.core.services.reminder_service import ReminderService
    from src.data.clients.postgres_client import AsyncSessionLocal
    from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
    from src.data.repositories.audit_repository import AuditRepository
    from src.data.repositories.collection_activity_repository import (
        CollectionActivityRepository,
    )
    from src.data.repositories.collection_case_repository import (
        CollectionCaseRepository,
    )
    from src.data.repositories.payment_promise_repository import (
        PaymentPromiseRepository,
    )
    from src.data.repositories.reminder_history_repository import (
        ReminderHistoryRepository,
    )
    from src.data.repositories.reminder_template_repository import (
        ReminderTemplateRepository,
    )
    from src.data.repositories.user_repository import UserRepository

    today = date.fromisoformat(today_str) if today_str else date.today()

    async with AsyncSessionLocal() as db:
        try:
            case_repo = CollectionCaseRepository(db)
            promise_repo = PaymentPromiseRepository(db)
            snapshot_repo = AgingSnapshotRepository(db)
            user_repo = UserRepository(db)
            activity_repo = CollectionActivityRepository(db)
            template_repo = ReminderTemplateRepository(db)
            history_repo = ReminderHistoryRepository(db)
            audit_repo = AuditRepository(db)

            activity_service = CollectionActivityService(activity_repo)
            audit_service = AuditService(audit_repo)
            reminder_service = ReminderService(
                case_repo=case_repo,
                template_repo=template_repo,
                history_repo=history_repo,
                activity_service=activity_service,
                audit_service=audit_service,
            )
            escalation_service = EscalationService(
                case_repo=case_repo,
                user_repo=user_repo,
                activity_service=activity_service,
                audit_service=audit_service,
            )
            case_service = CollectionCaseService(
                case_repo=case_repo,
                user_repo=user_repo,
                activity_service=activity_service,
                reminder_service=reminder_service,
                audit_service=audit_service,
            )

            scheduler = DailyAgingScheduler(
                db=db,
                case_repo=case_repo,
                promise_repo=promise_repo,
                snapshot_repo=snapshot_repo,
                case_service=case_service,
                activity_service=activity_service,
                reminder_service=reminder_service,
                escalation_service=escalation_service,
                audit_service=audit_service,
            )

            summary = await scheduler.monitor_collection_cases(today)
            await db.commit()

            logger.info(
                json.dumps(
                    {
                        "task_name": "monitor_collection_cases",
                        "execution_id": execution_id,
                        "event_type": "COLLECTIONS_MONITORING",
                        "status": "SUCCESS",
                        "summary": summary,
                    }
                )
            )
        except Exception as e:
            await db.rollback()
            logger.error(
                json.dumps(
                    {
                        "task_name": "monitor_collection_cases",
                        "execution_id": execution_id,
                        "event_type": "COLLECTIONS_MONITORING",
                        "status": "FAILED",
                        "error": str(e),
                    }
                )
            )
            raise e
        finally:
            from src.data.clients.postgres_client import engine

            await engine.dispose()


async def generate_reminders_async(
    execution_id: str, scheduled_at_str: str | None = None
) -> None:
    """Triggers evaluations and persistence of eligible reminders."""
    from src.core.services.audit_service import AuditService
    from src.core.services.collection_activity_service import CollectionActivityService
    from src.core.services.collection_case_service import CollectionCaseService
    from src.core.services.daily_aging_scheduler import DailyAgingScheduler
    from src.core.services.escalation_service import EscalationService
    from src.core.services.reminder_service import ReminderService
    from src.data.clients.postgres_client import AsyncSessionLocal
    from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
    from src.data.repositories.audit_repository import AuditRepository
    from src.data.repositories.collection_activity_repository import (
        CollectionActivityRepository,
    )
    from src.data.repositories.collection_case_repository import (
        CollectionCaseRepository,
    )
    from src.data.repositories.payment_promise_repository import (
        PaymentPromiseRepository,
    )
    from src.data.repositories.reminder_history_repository import (
        ReminderHistoryRepository,
    )
    from src.data.repositories.reminder_template_repository import (
        ReminderTemplateRepository,
    )
    from src.data.repositories.user_repository import UserRepository

    scheduled_at = (
        datetime.fromisoformat(scheduled_at_str) if scheduled_at_str else datetime.now()
    )

    async with AsyncSessionLocal() as db:
        try:
            case_repo = CollectionCaseRepository(db)
            promise_repo = PaymentPromiseRepository(db)
            snapshot_repo = AgingSnapshotRepository(db)
            user_repo = UserRepository(db)
            activity_repo = CollectionActivityRepository(db)
            template_repo = ReminderTemplateRepository(db)
            history_repo = ReminderHistoryRepository(db)
            audit_repo = AuditRepository(db)

            activity_service = CollectionActivityService(activity_repo)
            audit_service = AuditService(audit_repo)
            reminder_service = ReminderService(
                case_repo=case_repo,
                template_repo=template_repo,
                history_repo=history_repo,
                activity_service=activity_service,
                audit_service=audit_service,
            )
            escalation_service = EscalationService(
                case_repo=case_repo,
                user_repo=user_repo,
                activity_service=activity_service,
                audit_service=audit_service,
            )
            case_service = CollectionCaseService(
                case_repo=case_repo,
                user_repo=user_repo,
                activity_service=activity_service,
                reminder_service=reminder_service,
                audit_service=audit_service,
            )

            scheduler = DailyAgingScheduler(
                db=db,
                case_repo=case_repo,
                promise_repo=promise_repo,
                snapshot_repo=snapshot_repo,
                case_service=case_service,
                activity_service=activity_service,
                reminder_service=reminder_service,
                escalation_service=escalation_service,
                audit_service=audit_service,
            )

            created_count = await scheduler.generate_reminders(scheduled_at)
            await db.commit()

            logger.info(
                json.dumps(
                    {
                        "task_name": "generate_reminders",
                        "execution_id": execution_id,
                        "event_type": "REMINDER_GENERATION",
                        "status": "SUCCESS",
                        "reminders_count": created_count,
                    }
                )
            )
        except Exception as e:
            await db.rollback()
            logger.error(
                json.dumps(
                    {
                        "task_name": "generate_reminders",
                        "execution_id": execution_id,
                        "event_type": "REMINDER_GENERATION",
                        "status": "FAILED",
                        "error": str(e),
                    }
                )
            )
            raise e
        finally:
            from src.data.clients.postgres_client import engine

            await engine.dispose()


@celery_app.task(  # type: ignore[untyped-decorator]
    bind=True,
    name="src.background.tasks.collections_tasks.run_daily_aging",
    max_retries=2,
    acks_late=True,
    queue="aging_queue",
)
def run_daily_aging(self: Task, today_str: str | None = None) -> None:
    """Celery task wrapper for running daily aging updates."""
    execution_id = self.request.id or "manual"
    retry_count = self.request.retries
    try:
        _run_async(run_daily_aging_async(execution_id, today_str))
    except Exception as e:
        if retry_count < self.max_retries:
            logger.warning(
                json.dumps(
                    {
                        "task_name": "run_daily_aging",
                        "task_id": execution_id,
                        "retry_count": retry_count,
                        "status": "RETRY",
                        "exception_type": type(e).__name__,
                        "exception_message": str(e),
                    }
                )
            )
            raise self.retry(exc=e, countdown=2**retry_count) from e
        else:
            logger.error(
                json.dumps(
                    {
                        "task_name": "run_daily_aging",
                        "task_id": execution_id,
                        "retry_count": retry_count,
                        "status": "FATAL",
                        "exception_type": type(e).__name__,
                        "exception_message": str(e),
                    }
                )
            )
            raise e


@celery_app.task(  # type: ignore[untyped-decorator]
    bind=True,
    name="src.background.tasks.collections_tasks.monitor_collection_cases",
    max_retries=2,
    acks_late=True,
    queue="aging_queue",
)
def monitor_collection_cases(self: Task, today_str: str | None = None) -> None:
    """Celery task wrapper for running promise and escalation monitoring."""
    execution_id = self.request.id or "manual"
    retry_count = self.request.retries
    try:
        _run_async(monitor_collection_cases_async(execution_id, today_str))
    except Exception as e:
        if retry_count < self.max_retries:
            logger.warning(
                json.dumps(
                    {
                        "task_name": "monitor_collection_cases",
                        "task_id": execution_id,
                        "retry_count": retry_count,
                        "status": "RETRY",
                        "exception_type": type(e).__name__,
                        "exception_message": str(e),
                    }
                )
            )
            raise self.retry(exc=e, countdown=2**retry_count) from e
        else:
            logger.error(
                json.dumps(
                    {
                        "task_name": "monitor_collection_cases",
                        "task_id": execution_id,
                        "retry_count": retry_count,
                        "status": "FATAL",
                        "exception_type": type(e).__name__,
                        "exception_message": str(e),
                    }
                )
            )
            raise e


@celery_app.task(  # type: ignore[untyped-decorator]
    bind=True,
    name="src.background.tasks.collections_tasks.generate_reminders",
    max_retries=2,
    acks_late=True,
    queue="notification_queue",
)
def generate_reminders(self: Task, scheduled_at_str: str | None = None) -> None:
    """Celery task wrapper for running reminder generation."""
    execution_id = self.request.id or "manual"
    retry_count = self.request.retries
    try:
        _run_async(generate_reminders_async(execution_id, scheduled_at_str))
    except Exception as e:
        if retry_count < self.max_retries:
            logger.warning(
                json.dumps(
                    {
                        "task_name": "generate_reminders",
                        "task_id": execution_id,
                        "retry_count": retry_count,
                        "status": "RETRY",
                        "exception_type": type(e).__name__,
                        "exception_message": str(e),
                    }
                )
            )
            raise self.retry(exc=e, countdown=2**retry_count) from e
        else:
            logger.error(
                json.dumps(
                    {
                        "task_name": "generate_reminders",
                        "task_id": execution_id,
                        "retry_count": retry_count,
                        "status": "FATAL",
                        "exception_type": type(e).__name__,
                        "exception_message": str(e),
                    }
                )
            )
            raise e
