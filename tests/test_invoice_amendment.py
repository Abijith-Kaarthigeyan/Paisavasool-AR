from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from main import app
from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.gmail_send_service import GmailSendService
from src.core.services.invoice_amendment_service import InvoiceAmendmentService
from src.core.services.invoice_domain_service import InvoiceDomainService
from src.core.services.reminder_service import ReminderService
from src.data.clients.postgres_client import get_async_db
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_upload_batch import InvoiceUploadBatch
from src.data.models.postgres.payment import Payment
from src.data.models.postgres.payment_upload import PaymentUpload
from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.collection_activity_repository import (
    CollectionActivityRepository,
)
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.customer_credit_repository import CustomerCreditRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.invoice_version_repository import InvoiceVersionRepository
from src.data.repositories.payment_match_repository import PaymentMatchRepository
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


@pytest.fixture(autouse=True)
def override_db_dependency(db_session):
    async def _override_db():
        yield db_session

    app.dependency_overrides[get_async_db] = _override_db
    yield
    app.dependency_overrides.clear()


def build_amendment_service(db: AsyncSession) -> InvoiceAmendmentService:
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
    return InvoiceAmendmentService(
        invoice_repository=InvoiceRepository(db),
        invoice_version_repository=InvoiceVersionRepository(db),
        payment_match_repository=PaymentMatchRepository(db),
        collection_case_repository=case_repo,
        collection_case_service=case_service,
        collection_activity_service=activity_service,
        aging_snapshot_repository=AgingSnapshotRepository(db),
        customer_credit_repository=CustomerCreditRepository(db),
        audit_service=audit_service,
    )


@pytest.fixture
async def amendment_seed(db_session: AsyncSession):
    today = date.today()
    cust = Customer(customer_code="AMEND-CUST", customer_name="Amendment Corp")
    db_session.add(cust)
    await db_session.flush()

    batch = InvoiceUploadBatch(
        file_name="amend.zip",
        total_files=1,
        processed_files=1,
        success_count=1,
        failed_count=0,
        status="COMPLETED",
        uploaded_by=uuid4(),
    )
    db_session.add(batch)
    await db_session.flush()

    invoice = Invoice(
        invoice_number=f"AMEND-{uuid4().hex[:8]}",
        customer_id=cust.id,
        invoice_date=today - timedelta(days=30),
        due_date=today - timedelta(days=5),
        currency="INR",
        subtotal_amount=10000.00,
        tax_amount=1800.00,
        total_amount=11800.00,
        outstanding_amount=11800.00,
        status="OVERDUE",
        current_version=1,
        batch_id=batch.id,
    )
    db_session.add(invoice)
    await db_session.flush()

    inv_repo = InvoiceRepository(db_session)
    await inv_repo.create_invoice_item(
        invoice_id=invoice.id,
        description="Widget A",
        quantity=10,
        unit_price=1000.0,
        amount=10000.0,
    )

    case_repo = CollectionCaseRepository(db_session)
    case = await case_repo.create_collection_case(
        invoice_id=invoice.id,
        customer_id=cust.id,
        outstanding_amount_snapshot=11800.00,
        aging_bucket="0-30",
        priority="LOW",
        status="IN_PROGRESS",
    )

    pay_upload = PaymentUpload(
        file_name="pay.pdf",
        status="COMPLETED",
        uploaded_by=uuid4(),
    )
    db_session.add(pay_upload)
    await db_session.flush()

    payment = Payment(
        payment_upload_id=pay_upload.id,
        customer_id=cust.id,
        customer_name_original=cust.customer_name,
        payment_reference=f"REF-{uuid4().hex[:6]}",
        payment_amount=5000.00,
        payment_date=today,
        status="SETTLED",
    )
    db_session.add(payment)
    await db_session.flush()

    match_repo = PaymentMatchRepository(db_session)
    await match_repo.create_match(
        payment_id=payment.id,
        invoice_id=invoice.id,
        matched_amount=5000.00,
        confidence_score=100.0,
        match_type="MANUAL",
    )

    invoice_domain = InvoiceDomainService(InvoiceRepository(db_session))
    await invoice_domain.mark_partially_paid(invoice.id, 6800.00)

    return {
        "customer": cust,
        "invoice": invoice,
        "payment": payment,
        "case": case,
    }


@pytest.mark.asyncio
async def test_amendment_no_payments_updates_total(db_session, amendment_seed):
    service = build_amendment_service(db_session)
    inv_repo = InvoiceRepository(db_session)
    invoice = await inv_repo.get_by_id(amendment_seed["invoice"].id)

    invoice.status = "PENDING"
    invoice.outstanding_amount = 11800.00
    await inv_repo.update_invoice(invoice)

    match_repo = PaymentMatchRepository(db_session)
    for match in await match_repo.get_matches_by_invoice_id(invoice.id):
        match.is_deleted = True

    result = await service.amend_invoice(
        invoice.id,
        amendment_payload={
            "subtotal_amount": 8000.0,
            "tax_amount": 1440.0,
            "total_amount": 9440.0,
            "items": [
                {
                    "description": "Widget A (corrected)",
                    "quantity": 8,
                    "unit_price": 1000.0,
                    "amount": 8000.0,
                }
            ],
        },
        change_reason="Pricing correction",
    )

    assert result["version"] == 2
    assert result["total_amount"] == 9440.0
    assert result["outstanding_amount"] == 9440.0
    assert result["status"] == "OVERDUE"

    versions = await InvoiceVersionRepository(db_session).list_by_invoice_id(invoice.id)
    assert len(versions) == 1
    assert versions[0].version_number == 1


@pytest.mark.asyncio
async def test_partially_paid_amendment_reduced_to_paid(db_session, amendment_seed):
    service = build_amendment_service(db_session)
    invoice_id = amendment_seed["invoice"].id

    result = await service.amend_invoice(
        invoice_id,
        amendment_payload={
            "subtotal_amount": 4000.0,
            "tax_amount": 1000.0,
            "total_amount": 5000.0,
            "items": [
                {
                    "description": "Reduced scope",
                    "quantity": 4,
                    "unit_price": 1000.0,
                    "amount": 4000.0,
                }
            ],
        },
        change_reason="Customer correct on quantity",
    )

    assert result["status"] == "PAID"
    assert result["outstanding_amount"] == 0.0
    assert result["paid_amount"] == 5000.0

    case = await CollectionCaseRepository(db_session).get_active_by_invoice_id(
        invoice_id
    )
    assert case is None

    closed = await CollectionCaseRepository(db_session).get_cases_by_invoice_id(
        invoice_id
    )
    assert closed[0].status == "CLOSED"


@pytest.mark.asyncio
async def test_partially_paid_amendment_increased_stays_partial(
    db_session, amendment_seed
):
    service = build_amendment_service(db_session)
    invoice_id = amendment_seed["invoice"].id

    result = await service.amend_invoice(
        invoice_id,
        amendment_payload={
            "subtotal_amount": 15000.0,
            "tax_amount": 2700.0,
            "total_amount": 17700.0,
            "items": [
                {
                    "description": "Expanded scope",
                    "quantity": 15,
                    "unit_price": 1000.0,
                    "amount": 15000.0,
                }
            ],
        },
        change_reason="Missed line items added",
    )

    assert result["status"] == "PARTIALLY_PAID"
    assert result["outstanding_amount"] == 12700.0


@pytest.mark.asyncio
async def test_fully_paid_amendment_down_creates_credit(db_session, amendment_seed):
    service = build_amendment_service(db_session)
    inv_repo = InvoiceRepository(db_session)
    invoice_id = amendment_seed["invoice"].id

    inv_domain = InvoiceDomainService(inv_repo)
    await inv_domain.mark_paid(invoice_id)

    result = await service.amend_invoice(
        invoice_id,
        amendment_payload={
            "subtotal_amount": 3000.0,
            "tax_amount": 540.0,
            "total_amount": 3540.0,
            "items": [
                {
                    "description": "Reduced",
                    "quantity": 3,
                    "unit_price": 1000.0,
                    "amount": 3000.0,
                }
            ],
        },
        change_reason="Overbilled",
    )

    assert result["status"] == "PAID"
    assert result["credit_amount"] == 1460.0
    assert result["customer_credit_id"] is not None

    credits = await CustomerCreditRepository(db_session).get_credits_by_customer_id(
        amendment_seed["customer"].id
    )
    assert any(float(c.credit_amount) == 1460.0 for c in credits)


@pytest.mark.asyncio
async def test_amendment_updates_aging_snapshot(db_session, amendment_seed):
    service = build_amendment_service(db_session)
    invoice_id = amendment_seed["invoice"].id

    await service.amend_invoice(
        invoice_id,
        amendment_payload={
            "subtotal_amount": 4000.0,
            "tax_amount": 1000.0,
            "total_amount": 5000.0,
            "items": [
                {
                    "description": "Reduced",
                    "quantity": 4,
                    "unit_price": 1000.0,
                    "amount": 4000.0,
                }
            ],
        },
    )

    snap = await AgingSnapshotRepository(db_session).get_by_date_and_invoice(
        date.today(), invoice_id
    )
    assert snap is not None
    assert float(snap.outstanding_amount) == 0.0


@pytest.mark.asyncio
async def test_list_and_get_version_snapshot(db_session, amendment_seed):
    service = build_amendment_service(db_session)
    invoice_id = amendment_seed["invoice"].id

    await service.amend_invoice(
        invoice_id,
        amendment_payload={
            "subtotal_amount": 9000.0,
            "tax_amount": 1620.0,
            "total_amount": 10620.0,
            "items": [
                {
                    "description": "Adjusted",
                    "quantity": 9,
                    "unit_price": 1000.0,
                    "amount": 9000.0,
                }
            ],
        },
        change_reason="Tax fix",
    )

    versions = await service.list_versions(invoice_id)
    assert any(v["version_number"] == 1 and not v["is_current"] for v in versions)
    assert any(v["is_current"] and v["version_number"] == 2 for v in versions)

    v1 = await service.get_version_snapshot(invoice_id, 1)
    assert float(v1["invoice_snapshot"]["total_amount"]) == 11800.0
    assert v1["items_snapshot"][0]["description"] == "Widget A"

    current = await service.get_version_snapshot(invoice_id, 2)
    assert current["is_current"] is True
    assert float(current["invoice_snapshot"]["total_amount"]) == 10620.0
