from datetime import date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

# Scheduler & Tasks
from src.background.tasks.collections_tasks import (
    generate_reminders_async,
    monitor_collection_cases_async,
    run_daily_aging_async,
)
from src.data.models.postgres.aging_snapshot import AgingSnapshot
from src.data.models.postgres.collection_case import CollectionCase

# Models
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_upload_batch import InvoiceUploadBatch
from src.data.models.postgres.payment_promise import PaymentPromise
from src.data.models.postgres.reminder_history import ReminderHistory
from src.data.models.postgres.reminder_template import ReminderTemplate
from src.data.models.postgres.user_mapping import RoleMapping, UserMapping

TEST_DB_URL = "postgresql+asyncpg://paisavasool:paisavasool@127.0.0.1:5432/paisavasool"
test_engine = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
TestSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@pytest.fixture
async def db_session():
    """Provides an isolated database session for scheduler testing."""
    async with TestSessionLocal() as session, session.begin():
        # Mock commit/close to prevent actual database commit/closing and ensure rollbacks work
        async def mock_commit():
            await session.flush()

        async def mock_close():
            pass

        session.commit = mock_commit
        session.close = mock_close

        yield session
        await session.rollback()


@pytest.fixture(autouse=True)
def mock_celery_app_context():
    """Context patch if needed to prevent active broker bindings in test mode."""
    pass


@pytest.fixture
async def seed_scheduler_data(db_session: AsyncSession):
    """Seed data required for scheduler testing, including user mappings, a customer, invoices, and templates."""
    # 1. User role & manager/associate mapping
    res_assoc = await db_session.execute(
        select(RoleMapping).where(RoleMapping.role_name == "FINANCE_ASSOCIATE")
    )
    role_assoc = res_assoc.scalar_one_or_none()
    if not role_assoc:
        role_assoc = RoleMapping(
            id=uuid4(),
            role_name="FINANCE_ASSOCIATE",
            description="Finance Associate",
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
        db_session.add(role_assoc)
        await db_session.flush()

    res_mgr = await db_session.execute(
        select(RoleMapping).where(RoleMapping.role_name == "FINANCE_MANAGER")
    )
    role_mgr = res_mgr.scalar_one_or_none()
    if not role_mgr:
        role_mgr = RoleMapping(
            id=uuid4(),
            role_name="FINANCE_MANAGER",
            description="Finance Manager",
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
        db_session.add(role_mgr)
        await db_session.flush()

    mgr_uuid = UUID("00000000-0000-0000-0000-000000000201")
    assoc_uuid = UUID("00000000-0000-0000-0000-000000000202")

    # Clean up existing users with these emails to prevent conflicts
    for email in ["manager-sched@paisavasool.com", "associate-sched@paisavasool.com"]:
        res_user_by_email = await db_session.execute(
            select(UserMapping).where(UserMapping.email == email)
        )
        user_by_email = res_user_by_email.scalar_one_or_none()
        if user_by_email:
            await db_session.delete(user_by_email)
            await db_session.flush()

    # Clean up existing users with these IDs to prevent conflicts
    for uid in [mgr_uuid, assoc_uuid]:
        res_user_by_id = await db_session.execute(
            select(UserMapping).where(UserMapping.id == uid)
        )
        user_by_id = res_user_by_id.scalar_one_or_none()
        if user_by_id:
            await db_session.delete(user_by_id)
            await db_session.flush()

    mgr_user = UserMapping(
        id=mgr_uuid,
        email="manager-sched@paisavasool.com",
        first_name="Jane",
        last_name="Manager",
        password_hash="mock",
        role_id=role_mgr.id,
        is_active=True,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )
    assoc_user = UserMapping(
        id=assoc_uuid,
        email="associate-sched@paisavasool.com",
        first_name="John",
        last_name="Associate",
        password_hash="mock",
        role_id=role_assoc.id,
        manager_id=mgr_uuid,
        is_active=True,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )
    db_session.add_all([mgr_user, assoc_user])
    await db_session.flush()

    # 2. Customer
    cust = Customer(
        customer_code="CUST-SCHED-01",
        customer_name="SCHEDULER TEST CORP",
    )
    db_session.add(cust)
    await db_session.flush()

    # 3. Batch
    batch = InvoiceUploadBatch(
        file_name="sched_invoices.zip",
        total_files=1,
        processed_files=1,
        success_count=1,
        failed_count=0,
        status="COMPLETED",
        uploaded_by=uuid4(),
    )
    db_session.add(batch)
    await db_session.flush()

    # 4. Invoices
    today = date.today()

    # Overdue 15 days -> 0-30 bucket
    inv_overdue = Invoice(
        invoice_number="INV-SCHED-01",
        customer_id=cust.id,
        invoice_date=today - timedelta(days=30),
        due_date=today - timedelta(days=15),
        currency="INR",
        subtotal_amount=10000.00,
        tax_amount=0.0,
        total_amount=10000.00,
        outstanding_amount=10000.00,
        status="PENDING",
        batch_id=batch.id,
    )

    # Paid invoice -> should be ignored for cases, and should close case if one existed
    inv_paid = Invoice(
        invoice_number="INV-SCHED-02",
        customer_id=cust.id,
        invoice_date=today - timedelta(days=35),
        due_date=today - timedelta(days=20),
        currency="INR",
        subtotal_amount=5000.00,
        tax_amount=0.0,
        total_amount=5000.00,
        outstanding_amount=0.00,
        status="PAID",
        batch_id=batch.id,
    )

    db_session.add_all([inv_overdue, inv_paid])
    await db_session.flush()

    # 5. Templates
    # Check template_0_30
    res_t1 = await db_session.execute(
        select(ReminderTemplate).where(
            ReminderTemplate.id == UUID("00000000-0000-0000-0000-000000000010")
        )
    )
    template_0_30 = res_t1.scalar_one_or_none()
    if not template_0_30:
        res_t1_alt = await db_session.execute(
            select(ReminderTemplate).where(ReminderTemplate.aging_bucket == "0-30")
        )
        t_alt = res_t1_alt.scalar_one_or_none()
        if t_alt:
            await db_session.delete(t_alt)
            await db_session.flush()
        template_0_30 = ReminderTemplate(
            id=UUID("00000000-0000-0000-0000-000000000010"),
            aging_bucket="0-30",
            template_name="Friendly Reminder",
            subject="Friendly Reminder: Outstanding Invoice",
            body="Dear Customer, this is a friendly reminder that your invoice is past due.",
        )
        db_session.add(template_0_30)
        await db_session.flush()

    # Check template_31_60
    res_t2 = await db_session.execute(
        select(ReminderTemplate).where(
            ReminderTemplate.id == UUID("00000000-0000-0000-0000-000000000020")
        )
    )
    template_31_60 = res_t2.scalar_one_or_none()
    if not template_31_60:
        res_t2_alt = await db_session.execute(
            select(ReminderTemplate).where(ReminderTemplate.aging_bucket == "31-60")
        )
        t_alt2 = res_t2_alt.scalar_one_or_none()
        if t_alt2:
            await db_session.delete(t_alt2)
            await db_session.flush()
        template_31_60 = ReminderTemplate(
            id=UUID("00000000-0000-0000-0000-000000000020"),
            aging_bucket="31-60",
            template_name="Follow-Up Reminder",
            subject="Follow-Up Reminder: Outstanding Invoice",
            body="Dear Customer, your invoice is now significantly overdue.",
        )
        db_session.add(template_31_60)
        await db_session.flush()

    return {
        "customer": cust,
        "batch": batch,
        "associate": assoc_user,
        "manager": mgr_user,
        "invoices": {
            "overdue": inv_overdue,
            "paid": inv_paid,
        },
        "templates": {
            "0-30": template_0_30,
            "31-60": template_31_60,
        },
    }


@pytest.mark.asyncio
async def test_scheduler_daily_aging_creates_case(
    db_session: AsyncSession, seed_scheduler_data
):
    """Verify that daily aging run calculates buckets, snapshots, and creates collection cases."""
    # We patch AsyncSessionLocal inside postgres_client to return our test db_session
    import unittest.mock

    with (
        unittest.mock.patch(
            "src.data.clients.postgres_client.AsyncSessionLocal",
            return_value=db_session,
        ),
        unittest.mock.patch(
            "src.data.repositories.user_repository.UserRepository.get_active_finance_associates",
            new_callable=unittest.mock.AsyncMock,
        ) as mock_get_associates,
    ):
        mock_get_associates.return_value = [seed_scheduler_data["associate"]]
        # Trigger task
        await run_daily_aging_async("test-execution-1")

        # Verify collection case is created for the overdue invoice
        inv = seed_scheduler_data["invoices"]["overdue"]
        q_case = select(CollectionCase).where(
            CollectionCase.invoice_id == inv.id,
            CollectionCase.status == "OPEN",
        )
        res_case = await db_session.execute(q_case)
        case = res_case.scalar_one_or_none()

        assert case is not None
        assert case.aging_bucket == "0-30"
        assert case.priority == "LOW"
        assert case.assigned_to == seed_scheduler_data["associate"].id
        assert case.manager_id == seed_scheduler_data["manager"].id

        # Verify aging snapshot is created
        q_snapshot = select(AgingSnapshot).where(
            AgingSnapshot.invoice_id == inv.id,
            AgingSnapshot.snapshot_date == date.today(),
        )
        res_snapshot = await db_session.execute(q_snapshot)
        snapshot = res_snapshot.scalar_one_or_none()

        assert snapshot is not None
        assert snapshot.aging_bucket == "0-30"
        assert float(snapshot.outstanding_amount) == 10000.00


@pytest.mark.asyncio
async def test_scheduler_daily_aging_idempotency(
    db_session: AsyncSession, seed_scheduler_data
):
    """Verify that running daily aging multiple times updates snapshots and does not duplicate cases."""
    import unittest.mock

    with (
        unittest.mock.patch(
            "src.data.clients.postgres_client.AsyncSessionLocal",
            return_value=db_session,
        ),
        unittest.mock.patch(
            "src.data.repositories.user_repository.UserRepository.get_active_finance_associates",
            new_callable=unittest.mock.AsyncMock,
        ) as mock_get_associates,
    ):
        mock_get_associates.return_value = [seed_scheduler_data["associate"]]
        # Run twice
        await run_daily_aging_async("test-execution-1")
        await run_daily_aging_async("test-execution-2")

        # Check total cases for overdue invoice
        inv = seed_scheduler_data["invoices"]["overdue"]
        q_cases = select(CollectionCase).where(CollectionCase.invoice_id == inv.id)
        res_cases = await db_session.execute(q_cases)
        cases = res_cases.scalars().all()

        assert len(cases) == 1


@pytest.mark.asyncio
async def test_scheduler_daily_aging_preserves_snapshot_after_partial_payment(
    db_session: AsyncSession, seed_scheduler_data
):
    """Aging must keep the contacted-amount baseline after a partial payment.

    Collected/effectiveness metrics are snapshot - live outstanding. Rewriting the
    snapshot to the post-payment balance would zero those dashboard widgets.
    """
    import unittest.mock

    inv = seed_scheduler_data["invoices"]["overdue"]
    cust = seed_scheduler_data["customer"]
    assoc = seed_scheduler_data["associate"]
    mgr = seed_scheduler_data["manager"]

    case = CollectionCase(
        invoice_id=inv.id,
        customer_id=cust.id,
        outstanding_amount_snapshot=10000.00,
        aging_bucket="0-30",
        priority="LOW",
        status="IN_PROGRESS",
        assigned_to=assoc.id,
        manager_id=mgr.id,
    )
    db_session.add(case)
    await db_session.flush()

    # Simulate partial payment reducing live outstanding only
    inv.outstanding_amount = 6000.00
    inv.status = "PARTIALLY_PAID"
    await db_session.flush()

    with (
        unittest.mock.patch(
            "src.data.clients.postgres_client.AsyncSessionLocal",
            return_value=db_session,
        ),
        unittest.mock.patch(
            "src.data.repositories.user_repository.UserRepository.get_active_finance_associates",
            new_callable=unittest.mock.AsyncMock,
        ) as mock_get_associates,
    ):
        mock_get_associates.return_value = [seed_scheduler_data["associate"]]
        await run_daily_aging_async("test-partial-pay-aging")

    await db_session.refresh(case)
    assert float(case.outstanding_amount_snapshot) == 10000.00
    collected = float(case.outstanding_amount_snapshot) - float(inv.outstanding_amount)
    assert collected == 4000.00


@pytest.mark.asyncio
async def test_scheduler_promise_monitoring_escalates_broken(
    db_session: AsyncSession, seed_scheduler_data
):
    """Verify that monitoring detects broken promises, updates promise status, and auto-escalates."""
    import unittest.mock

    inv = seed_scheduler_data["invoices"]["overdue"]
    cust = seed_scheduler_data["customer"]
    assoc = seed_scheduler_data["associate"]
    mgr = seed_scheduler_data["manager"]

    # 1. Create a Collection Case
    case = CollectionCase(
        invoice_id=inv.id,
        customer_id=cust.id,
        outstanding_amount_snapshot=10000.00,
        aging_bucket="0-30",
        priority="LOW",
        status="PROMISED",
        assigned_to=assoc.id,
        manager_id=mgr.id,
    )
    db_session.add(case)
    await db_session.flush()

    # 2. Add an expired payment promise
    promise = PaymentPromise(
        collection_case_id=case.id,
        promised_amount=5000.00,
        promised_date=date.today() - timedelta(days=2),  # Expired promised date
        status="ACTIVE",
    )
    db_session.add(promise)
    await db_session.flush()

    with unittest.mock.patch(
        "src.data.clients.postgres_client.AsyncSessionLocal",
        return_value=db_session,
    ):
        # Trigger monitoring
        await monitor_collection_cases_async("test-execution-1")

        # Verify promise status is updated to BROKEN
        await db_session.refresh(promise)
        assert promise.status == "BROKEN"

        # Verify case status is updated to ESCALATED
        await db_session.refresh(case)
        assert case.status == "ESCALATED"
        assert case.escalated_to_manager_id == mgr.id
        assert case.escalated_at is not None


@pytest.mark.asyncio
async def test_scheduler_reminders_generation_with_interval_checks(
    db_session: AsyncSession, seed_scheduler_data
):
    """Verify that reminders generation creates history records and respects frequency intervals."""
    import unittest.mock

    inv = seed_scheduler_data["invoices"]["overdue"]
    cust = seed_scheduler_data["customer"]
    assoc = seed_scheduler_data["associate"]
    mgr = seed_scheduler_data["manager"]

    # Create a Collection Case
    case = CollectionCase(
        invoice_id=inv.id,
        customer_id=cust.id,
        outstanding_amount_snapshot=10000.00,
        aging_bucket="0-30",  # Requires friendly reminder template (0-30 bucket) -> interval 14 days
        priority="LOW",
        status="IN_PROGRESS",
        assigned_to=assoc.id,
        manager_id=mgr.id,
    )
    db_session.add(case)
    await db_session.flush()

    from src.core.services.gmail_send_service import SendResult

    mock_send = unittest.mock.AsyncMock(
        return_value=SendResult(
            gmail_message_id="msg-1",
            gmail_thread_id="thread-1",
            rfc_message_id="<msg-1@gmail.com>",
            sent=True,
        )
    )

    with (
        unittest.mock.patch(
            "src.data.clients.postgres_client.AsyncSessionLocal",
            return_value=db_session,
        ),
        unittest.mock.patch(
            "src.core.services.gmail_send_service.GmailSendService.send_email",
            mock_send,
        ),
    ):
        # 1. Run reminder task (should generate first reminder: #1)
        await generate_reminders_async("execution-1", datetime.now().isoformat())

        q_history = select(ReminderHistory).where(
            ReminderHistory.collection_case_id == case.id
        )
        res_history = await db_session.execute(q_history)
        history_items = res_history.scalars().all()

        assert len(history_items) == 1
        assert history_items[0].reminder_number == 1
        assert history_items[0].status == "SENT"

        # 2. Run reminder task again on same day (interval not elapsed -> should skip)
        await generate_reminders_async("execution-2", datetime.now().isoformat())

        res_history_2 = await db_session.execute(q_history)
        assert len(res_history_2.scalars().all()) == 1  # Still only 1 reminder

        # 3. Simulate 15 days passing and run again (interval elapsed -> should generate #2)
        future_time = datetime.now() + timedelta(days=15)
        await generate_reminders_async("execution-3", future_time.isoformat())

        res_history_3 = await db_session.execute(
            select(ReminderHistory)
            .where(ReminderHistory.collection_case_id == case.id)
            .order_by(ReminderHistory.reminder_number.asc())
        )
        all_reminders = res_history_3.scalars().all()

        assert len(all_reminders) == 2
        assert all_reminders[1].reminder_number == 2
        assert all_reminders[1].status == "SENT"
