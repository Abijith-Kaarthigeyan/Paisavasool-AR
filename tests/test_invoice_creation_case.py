"""Tests for immediate collection-case creation on invoice upload."""

from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.gmail_send_service import GmailSendService
from src.core.services.invoice_creation_service import InvoiceCreationService
from src.core.services.reminder_service import ReminderService
from src.data.models.postgres.aging_snapshot import AgingSnapshot
from src.data.models.postgres.collection_case import CollectionCase
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.invoice_upload_batch import InvoiceUploadBatch
from src.data.models.postgres.user_mapping import RoleMapping, UserMapping
from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.collection_activity_repository import (
    CollectionActivityRepository,
)
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.reminder_history_repository import ReminderHistoryRepository
from src.data.repositories.reminder_template_repository import (
    ReminderTemplateRepository,
)
from src.data.repositories.user_repository import UserRepository

TEST_DB_URL = "postgresql+asyncpg://paisavasool:paisavasool@127.0.0.1:5432/paisavasool"
test_engine = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
TestSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@pytest.fixture
async def db_session():
    async with TestSessionLocal() as session, session.begin():
        yield session
        await session.rollback()


def build_invoice_creation_service(db: AsyncSession) -> InvoiceCreationService:
    audit_service = AuditService(AuditRepository(db))
    activity_service = CollectionActivityService(CollectionActivityRepository(db))
    case_repo = CollectionCaseRepository(db)
    reminder_service = ReminderService(
        case_repo=case_repo,
        template_repo=ReminderTemplateRepository(db),
        history_repo=ReminderHistoryRepository(db),
        activity_service=activity_service,
        audit_service=audit_service,
        gmail_send_service=GmailSendService(),
    )
    case_service = CollectionCaseService(
        case_repo=case_repo,
        user_repo=UserRepository(db),
        activity_service=activity_service,
        reminder_service=reminder_service,
        audit_service=audit_service,
    )
    return InvoiceCreationService(
        invoice_repository=InvoiceRepository(db),
        collection_case_service=case_service,
        aging_snapshot_repository=AgingSnapshotRepository(db),
    )


async def _seed_customer_and_batch(db_session: AsyncSession):
    cust = Customer(
        customer_code=f"CUST-CREATE-{uuid4().hex[:8]}",
        customer_name="INVOICE CREATE TEST CORP",
    )
    db_session.add(cust)
    await db_session.flush()

    batch = InvoiceUploadBatch(
        file_name="create_invoices.zip",
        total_files=1,
        processed_files=0,
        success_count=0,
        failed_count=0,
        status="PROCESSING",
        uploaded_by=uuid4(),
    )
    db_session.add(batch)
    await db_session.flush()
    return cust, batch


async def _seed_associate(db_session: AsyncSession):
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

    mgr_uuid = UUID("00000000-0000-0000-0000-000000000301")
    assoc_uuid = UUID("00000000-0000-0000-0000-000000000302")

    for email in ["manager-create@paisavasool.com", "associate-create@paisavasool.com"]:
        res = await db_session.execute(
            select(UserMapping).where(UserMapping.email == email)
        )
        existing = res.scalar_one_or_none()
        if existing:
            await db_session.delete(existing)
            await db_session.flush()

    for uid in [mgr_uuid, assoc_uuid]:
        res = await db_session.execute(select(UserMapping).where(UserMapping.id == uid))
        existing = res.scalar_one_or_none()
        if existing:
            await db_session.delete(existing)
            await db_session.flush()

    mgr_user = UserMapping(
        id=mgr_uuid,
        email="manager-create@paisavasool.com",
        first_name="Create",
        last_name="Manager",
        password_hash="mock",
        role_id=role_mgr.id,
        is_active=True,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )
    assoc_user = UserMapping(
        id=assoc_uuid,
        email="associate-create@paisavasool.com",
        first_name="Create",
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
    return assoc_user


@pytest.mark.asyncio
async def test_create_invoice_creates_case_when_overdue(db_session: AsyncSession):
    """Overdue invoices should get a collection case immediately on create."""
    cust, batch = await _seed_customer_and_batch(db_session)
    associate = await _seed_associate(db_session)
    today = date.today()
    service = build_invoice_creation_service(db_session)

    with patch.object(
        UserRepository,
        "get_active_finance_associates",
        new_callable=AsyncMock,
        return_value=[associate],
    ):
        invoice = await service.create_invoice(
            invoice_number=f"INV-CREATE-OVERDUE-{uuid4().hex[:6]}",
            customer_id=cust.id,
            invoice_date=today - timedelta(days=30),
            due_date=today - timedelta(days=10),
            currency="INR",
            subtotal_amount=5000.0,
            tax_amount=0.0,
            total_amount=5000.0,
            batch_id=batch.id,
            today=today,
        )

    case_result = await db_session.execute(
        select(CollectionCase).where(
            CollectionCase.invoice_id == invoice.id,
            CollectionCase.status == "OPEN",
        )
    )
    case = case_result.scalar_one_or_none()
    assert case is not None
    assert case.aging_bucket == "0-30"
    assert case.priority == "LOW"
    assert case.assigned_to == associate.id

    snapshot_result = await db_session.execute(
        select(AgingSnapshot).where(
            AgingSnapshot.invoice_id == invoice.id,
            AgingSnapshot.snapshot_date == today,
        )
    )
    snapshot = snapshot_result.scalar_one_or_none()
    assert snapshot is not None
    assert snapshot.aging_bucket == "0-30"


@pytest.mark.asyncio
async def test_create_invoice_skips_case_when_current(db_session: AsyncSession):
    """Not-yet-due invoices should not create a collection case on upload."""
    cust, batch = await _seed_customer_and_batch(db_session)
    today = date.today()
    service = build_invoice_creation_service(db_session)

    invoice = await service.create_invoice(
        invoice_number=f"INV-CREATE-CURRENT-{uuid4().hex[:6]}",
        customer_id=cust.id,
        invoice_date=today,
        due_date=today + timedelta(days=15),
        currency="INR",
        subtotal_amount=2500.0,
        tax_amount=0.0,
        total_amount=2500.0,
        batch_id=batch.id,
        today=today,
    )

    case_result = await db_session.execute(
        select(CollectionCase).where(CollectionCase.invoice_id == invoice.id)
    )
    assert case_result.scalar_one_or_none() is None

    snapshot_result = await db_session.execute(
        select(AgingSnapshot).where(
            AgingSnapshot.invoice_id == invoice.id,
            AgingSnapshot.snapshot_date == today,
        )
    )
    snapshot = snapshot_result.scalar_one_or_none()
    assert snapshot is not None
    assert snapshot.aging_bucket == "CURRENT"


@pytest.mark.asyncio
async def test_create_invoice_case_creation_is_idempotent(db_session: AsyncSession):
    """Calling ensure twice must not create duplicate active cases."""
    cust, batch = await _seed_customer_and_batch(db_session)
    associate = await _seed_associate(db_session)
    today = date.today()
    service = build_invoice_creation_service(db_session)

    with patch.object(
        UserRepository,
        "get_active_finance_associates",
        new_callable=AsyncMock,
        return_value=[associate],
    ):
        invoice = await service.create_invoice(
            invoice_number=f"INV-CREATE-IDEM-{uuid4().hex[:6]}",
            customer_id=cust.id,
            invoice_date=today - timedelta(days=40),
            due_date=today - timedelta(days=20),
            currency="INR",
            subtotal_amount=8000.0,
            tax_amount=0.0,
            total_amount=8000.0,
            batch_id=batch.id,
            today=today,
        )
        again = await service.collection_case_service.ensure_case_for_overdue_invoice(
            invoice_id=invoice.id,
            customer_id=invoice.customer_id,
            due_date=invoice.due_date,
            outstanding_amount=float(invoice.outstanding_amount),
            today=today,
        )

    cases_result = await db_session.execute(
        select(CollectionCase).where(CollectionCase.invoice_id == invoice.id)
    )
    cases = list(cases_result.scalars().all())
    assert len(cases) == 1
    assert again is not None
    assert again.id == cases[0].id
