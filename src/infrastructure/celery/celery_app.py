from typing import Any

from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_process_init
from kombu import Queue

from src.config.settings import settings

celery_app = Celery(
    "paisavasool",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=[
        "src.background.tasks.payment_matching_tasks",
        "src.background.tasks.collections_tasks",
        "src.background.tasks.email_tasks",
    ],
)


@worker_process_init.connect  # type: ignore[untyped-decorator]
def init_worker_process(*args: Any, **kwargs: Any) -> None:
    """Disposes database engine pool upon worker child process start to prevent shared loop sockets."""
    try:
        from src.data.clients.postgres_client import engine

        engine.sync_engine.dispose()
    except Exception as e:
        import logging

        logging.getLogger("paisavasool.ar").error(
            "Failed to dispose engine connection pool on worker startup: %s", e
        )


celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
    # Celery Reliability Rules:
    # Redis restart must not lose in-flight matching tasks.
    # Late acknowledgment ensures tasks are acknowledged only after successful completion.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # CELERY QUEUE CONFIGURATION
    task_default_queue="celery",
    task_queues=[
        Queue("celery"),
        Queue("payment_matching"),
        Queue("aging_queue"),
        Queue("notification_queue"),
        Queue("email_intake"),
    ],
    task_routes={
        "src.background.tasks.payment_matching_tasks.process_payment_matching_task": {
            "queue": "payment_matching"
        },
        "src.background.tasks.collections_tasks.run_daily_aging": {
            "queue": "aging_queue"
        },
        "src.background.tasks.collections_tasks.monitor_collection_cases": {
            "queue": "aging_queue"
        },
        "src.background.tasks.collections_tasks.generate_reminders": {
            "queue": "notification_queue"
        },
        "src.background.tasks.email_tasks.retry_dispute_case_creation_task": {
            "queue": "email_intake"
        },
    },
    beat_schedule={
        "run-daily-aging-job": {
            "task": "src.background.tasks.collections_tasks.run_daily_aging",
            "schedule": crontab(minute="*/5"),
        },
        "monitor-collection-cases-job": {
            "task": "src.background.tasks.collections_tasks.monitor_collection_cases",
            "schedule": crontab(minute="*/5"),
        },
        "generate-reminders-job": {
            "task": "src.background.tasks.collections_tasks.generate_reminders",
            "schedule": crontab(minute="*/5"),
        },
    },
)
