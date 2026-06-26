from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.data.models.postgres.aging_snapshot import AgingSnapshot
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_upload_batch import InvoiceUploadBatch
from src.data.repositories.collection_activity_repository import (
    CollectionActivityRepository,
)
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.payment_promise_repository import PaymentPromiseRepository

TEST_DB_URL = "postgresql+asyncpg://paisavasool:paisavasool@127.0.0.1:5432/paisavasool"
test_engine = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
TestSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@pytest.fixture
async def db_session():
    """Provides an isolated database session for database repository testing."""
    async with TestSessionLocal() as session, session.begin():
        yield session
        await session.rollback()


@pytest.fixture
async def seed_ar_data(db_session: AsyncSession):
    """Seed Customer and Invoice required for foreign keys in Collections tables."""
    cust = Customer(
        customer_code=f"CUST-{uuid4().hex[:6].upper()}",
        customer_name="TEST CO LTD",
    )
    db_session.add(cust)
    await db_session.flush()

    batch = InvoiceUploadBatch(
        file_name="test.zip",
        total_files=1,
        processed_files=1,
        success_count=1,
        failed_count=0,
        status="COMPLETED",
        uploaded_by=uuid4(),
    )
    db_session.add(batch)
    await db_session.flush()

    inv = Invoice(
        invoice_number=f"INV-{uuid4().hex[:6].upper()}",
        customer_id=cust.id,
        invoice_date=date.today() - timedelta(days=20),
        due_date=date.today() - timedelta(days=5),
        currency="INR",
        subtotal_amount=1000.00,
        tax_amount=180.00,
        total_amount=1180.00,
        outstanding_amount=1180.00,
        status="PENDING",
        batch_id=batch.id,
    )
    db_session.add(inv)
    await db_session.flush()

    return {"customer": cust, "invoice": inv}


@pytest.mark.asyncio
async def test_case_repository_operations(db_session: AsyncSession, seed_ar_data):
    """Test CollectionCaseRepository CRUD operations."""
    case_repo = CollectionCaseRepository(db_session)
    invoice = seed_ar_data["invoice"]
    customer = seed_ar_data["customer"]

    # 1. Create Collection Case
    case = await case_repo.create_collection_case(
        invoice_id=invoice.id,
        customer_id=customer.id,
        outstanding_amount_snapshot=float(invoice.outstanding_amount),
        aging_bucket="0-30",
        priority="LOW",
        status="OPEN",
    )

    assert case.id is not None
    assert case.status == "OPEN"
    assert float(case.outstanding_amount_snapshot) == 1180.00

    # 2. Get active by invoice ID
    active_case = await case_repo.get_active_by_invoice_id(invoice.id)
    assert active_case is not None
    assert active_case.id == case.id

    # 3. Update status
    case.status = "IN_PROGRESS"
    await case_repo.update_collection_case(case)
    updated = await case_repo.get_by_id(case.id)
    assert updated.status == "IN_PROGRESS"

    # 4. Aging summary metrics
    summary = await case_repo.get_aging_summary()
    assert summary["0-30"] == 1180.00


@pytest.mark.asyncio
async def test_aging_summary_ignores_invoice_snapshots(
    db_session: AsyncSession, seed_ar_data
):
    """Open collection cases are the source of truth for collections aging analytics."""
    case_repo = CollectionCaseRepository(db_session)
    invoice = seed_ar_data["invoice"]
    customer = seed_ar_data["customer"]

    await case_repo.create_collection_case(
        invoice_id=invoice.id,
        customer_id=customer.id,
        outstanding_amount_snapshot=float(invoice.outstanding_amount),
        aging_bucket="61-90",
        priority="HIGH",
        status="IN_PROGRESS",
    )

    db_session.add(
        AgingSnapshot(
            snapshot_date=date.today(),
            customer_id=customer.id,
            invoice_id=invoice.id,
            outstanding_amount=2800.00,
            aging_bucket="CURRENT",
        )
    )
    await db_session.flush()

    summary = await case_repo.get_aging_summary()
    assert summary["CURRENT"] == 0.0
    assert summary["61-90"] == 1180.00


@pytest.mark.asyncio
async def test_activity_repository_operations(db_session: AsyncSession, seed_ar_data):
    """Test CollectionActivityRepository operations."""
    case_repo = CollectionCaseRepository(db_session)
    activity_repo = CollectionActivityRepository(db_session)
    invoice = seed_ar_data["invoice"]
    customer = seed_ar_data["customer"]

    case = await case_repo.create_collection_case(
        invoice_id=invoice.id,
        customer_id=customer.id,
        outstanding_amount_snapshot=float(invoice.outstanding_amount),
        aging_bucket="0-30",
        priority="LOW",
    )

    # 1. Log Activity
    activity = await activity_repo.create_activity(
        collection_case_id=case.id,
        activity_type="CALL_MADE",
        notes="Called customer AP team",
    )

    assert activity.id is not None
    assert activity.activity_type == "CALL_MADE"

    # 2. Duplicate Check
    assert (
        await activity_repo.check_identical_exists(
            case.id, "CALL_MADE", "Called customer AP team"
        )
        is True
    )
    assert await activity_repo.check_identical_exists(case.id, "EMAIL_SENT") is False


@pytest.mark.asyncio
async def test_promise_repository_operations(db_session: AsyncSession, seed_ar_data):
    """Test PaymentPromiseRepository operations."""
    case_repo = CollectionCaseRepository(db_session)
    promise_repo = PaymentPromiseRepository(db_session)
    invoice = seed_ar_data["invoice"]
    customer = seed_ar_data["customer"]

    case = await case_repo.create_collection_case(
        invoice_id=invoice.id,
        customer_id=customer.id,
        outstanding_amount_snapshot=float(invoice.outstanding_amount),
        aging_bucket="0-30",
        priority="LOW",
    )

    # 1. Create active promise
    promise = await promise_repo.create_promise(
        collection_case_id=case.id,
        promised_amount=500.00,
        promised_date=date.today() + timedelta(days=10),
    )

    assert promise.id is not None
    assert promise.status == "ACTIVE"

    # 2. Get active by case
    active_promise = await promise_repo.get_active_by_case_id(case.id)
    assert active_promise is not None
    assert active_promise.id == promise.id

    # 3. Mark broken and update
    promise.status = "BROKEN"
    await promise_repo.update_promise(promise)
    broken_promise = await promise_repo.get_by_id(promise.id)
    assert broken_promise.status == "BROKEN"
