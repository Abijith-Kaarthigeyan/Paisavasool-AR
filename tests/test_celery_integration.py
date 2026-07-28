from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.background.tasks.payment_matching_tasks import (
    process_payment_matching_task,
    requeue_stuck_payment_uploads,
    run_matching_workflow_async,
)
from src.data.repositories.payment_upload_repository import PaymentUploadRepository

TEST_DB_URL = "postgresql+asyncpg://paisavasool:paisavasool@127.0.0.1:5432/paisavasool"
test_engine = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
TestSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@pytest.fixture
async def db_session():
    """Provides an isolated database session for repository/service testing."""
    async with TestSessionLocal() as session, session.begin():
        yield session
        await session.rollback()


@pytest.mark.asyncio
@patch("src.background.tasks.payment_matching_tasks.redis.Redis.from_url")
@patch("src.background.tasks.payment_matching_tasks.run_matching_workflow_async")
async def test_process_payment_matching_task_success(
    mock_run_workflow, mock_redis_from_url
):
    """Verifies that the Celery task acquires the lock and runs the workflow successfully."""
    mock_redis = MagicMock()
    mock_redis.set.return_value = True  # lock acquired
    mock_redis_from_url.return_value = mock_redis

    mock_run_workflow.return_value = None

    payment_upload_id = uuid4()

    # Run the task directly (simulating Celery execution)
    # We mock the task request context
    task_self = MagicMock()
    task_self.request.id = "test-task-id"
    task_self.request.retries = 0
    task_self.max_retries = 2

    process_payment_matching_task.run.__func__(task_self, str(payment_upload_id))

    # Assert lock was checked and set with 30 minutes (1800s) TTL
    mock_redis.set.assert_called_once_with(
        f"payment_matching:{payment_upload_id}", "locked", nx=True, ex=1800
    )
    # Assert workflow was called
    mock_run_workflow.assert_called_once_with(payment_upload_id)
    # Assert lock was deleted/released
    mock_redis.delete.assert_called_once_with(f"payment_matching:{payment_upload_id}")


@pytest.mark.asyncio
@patch("src.background.tasks.payment_matching_tasks.redis.Redis.from_url")
@patch("src.background.tasks.payment_matching_tasks.run_matching_workflow_async")
async def test_process_payment_matching_task_lock_exists(
    mock_run_workflow, mock_redis_from_url
):
    """Verifies that the task skips execution if the Redis lock is already active."""
    mock_redis = MagicMock()
    mock_redis.set.return_value = False  # lock already exists
    mock_redis_from_url.return_value = mock_redis

    payment_upload_id = uuid4()

    task_self = MagicMock()
    task_self.request.id = "test-task-id"
    task_self.request.retries = 0
    task_self.max_retries = 2

    process_payment_matching_task.run.__func__(task_self, str(payment_upload_id))

    # Assert workflow was NOT called
    mock_run_workflow.assert_not_called()
    # Assert lock delete was NOT called (we don't delete lock if we didn't acquire it)
    mock_redis.delete.assert_not_called()


@pytest.mark.asyncio
async def test_run_matching_workflow_idempotency_skip(db_session: AsyncSession):
    """Verifies that run_matching_workflow_async skips execution if status is already MATCHED."""
    # Create a PaymentUpload record with MATCHED status
    upload_repo = PaymentUploadRepository(db_session)
    payment_upload = await upload_repo.create_payment_upload(
        file_name="receipt.pdf",
        raw_text="Payment of 500",
        uploaded_by=uuid4(),
    )
    payment_upload.status = "MATCHED"
    await upload_repo.update_payment_upload(payment_upload)
    await db_session.flush()

    with (
        patch(
            "src.control.agents.orchestrator_agent.PaymentMatchingWorkflow"
        ) as mock_workflow_cls,
        patch(
            "src.background.tasks.payment_matching_tasks.AsyncSessionLocal",
            return_value=db_session,
        ),
    ):
        await run_matching_workflow_async(payment_upload.id)

        # Workflow should not be instantiated or invoked
        mock_workflow_cls.assert_not_called()


@pytest.mark.asyncio
@patch("src.background.tasks.payment_matching_tasks.redis.Redis.from_url")
@patch("src.background.tasks.payment_matching_tasks.run_matching_workflow_async")
@patch("src.background.tasks.payment_matching_tasks.handle_task_failure_async")
async def test_process_payment_matching_task_retry_and_exhaustion(
    mock_handle_failure, mock_run_workflow, mock_redis_from_url
):
    """Verifies Celery retry strategy and failure status update on exhaustion."""
    mock_redis = MagicMock()
    mock_redis.set.return_value = True  # lock acquired
    mock_redis_from_url.return_value = mock_redis

    # Force workflow run to raise error
    mock_run_workflow.side_effect = RuntimeError("Database connection lost")

    payment_upload_id = uuid4()

    task_self = MagicMock()
    task_self.request.id = "test-task-id"
    task_self.request.retries = 0
    task_self.max_retries = 2
    task_self.retry.side_effect = Exception("Retry Triggered")

    # 1. Test first failure triggers Celery task retry and releases lock
    with pytest.raises(Exception, match="Retry Triggered"):
        process_payment_matching_task.run.__func__(task_self, str(payment_upload_id))

    task_self.retry.assert_called_once()
    mock_redis.delete.assert_called_with(f"payment_matching:{payment_upload_id}")
    mock_handle_failure.assert_not_called()

    # 2. Test retry exhaustion (retry count = 2 / max_retries = 2)
    task_self.request.retries = 2
    task_self.retry.reset_mock()
    mock_redis.delete.reset_mock()

    with pytest.raises(RuntimeError, match="Database connection lost"):
        process_payment_matching_task.run.__func__(task_self, str(payment_upload_id))

    task_self.retry.assert_not_called()
    mock_handle_failure.assert_called_once_with(
        payment_upload_id, "Database connection lost"
    )
    mock_redis.delete.assert_called_with(f"payment_matching:{payment_upload_id}")


@pytest.mark.asyncio
async def test_requeue_stuck_payment_uploads(db_session: AsyncSession):
    """Verifies that requeue_stuck_payment_uploads detects stuck processing uploads and requeues them."""
    from sqlalchemy import select

    from src.data.models.postgres.payment_upload import PaymentUpload

    # 0. Count pre-existing stuck uploads to handle test DB persistence
    cutoff_time_limit = datetime.now(UTC) - timedelta(minutes=30)
    query = select(PaymentUpload).where(
        PaymentUpload.status == "PROCESSING",
        PaymentUpload.processing_started_at <= cutoff_time_limit,
        PaymentUpload.is_deleted.is_(False),
    )
    res = await db_session.execute(query)
    pre_existing_stuck_count = len(res.scalars().all())

    upload_repo = PaymentUploadRepository(db_session)
    user_id = uuid4()

    # 1. Stuck upload: status=PROCESSING, started_at older than 30 minutes
    stuck_upload = await upload_repo.create_payment_upload(
        file_name="stuck.pdf",
        raw_text="Stuck upload info",
        uploaded_by=user_id,
    )
    stuck_upload.status = "PROCESSING"
    stuck_upload.processing_started_at = datetime.now(UTC) - timedelta(minutes=45)
    await upload_repo.update_payment_upload(stuck_upload)

    # 2. Fresh upload: status=PROCESSING, started_at fresh
    fresh_upload = await upload_repo.create_payment_upload(
        file_name="fresh.pdf",
        raw_text="Fresh upload info",
        uploaded_by=user_id,
    )
    fresh_upload.status = "PROCESSING"
    fresh_upload.processing_started_at = datetime.now(UTC) - timedelta(minutes=5)
    await upload_repo.update_payment_upload(fresh_upload)

    # 3. Completed upload: status=MATCHED, started_at old
    completed_upload = await upload_repo.create_payment_upload(
        file_name="completed.pdf",
        raw_text="Completed upload info",
        uploaded_by=user_id,
    )
    completed_upload.status = "MATCHED"
    completed_upload.processing_started_at = datetime.now(UTC) - timedelta(minutes=50)
    await upload_repo.update_payment_upload(completed_upload)

    await db_session.flush()

    # Mock Celery delay method and AsyncSessionLocal
    with (
        patch(
            "src.background.tasks.payment_matching_tasks.process_payment_matching_task.delay"
        ) as mock_delay,
        patch(
            "src.background.tasks.payment_matching_tasks.AsyncSessionLocal",
            return_value=db_session,
        ),
    ):
        requeued_count = await requeue_stuck_payment_uploads(older_than_minutes=30)

        assert requeued_count == pre_existing_stuck_count + 1
        assert mock_delay.call_count == pre_existing_stuck_count + 1
        mock_delay.assert_any_call(str(stuck_upload.id))

        # Ensure that fresh and completed uploads are not requeued
        for call in mock_delay.call_args_list:
            args, kwargs = call
            assert args[0] != str(fresh_upload.id)
            assert args[0] != str(completed_upload.id)
