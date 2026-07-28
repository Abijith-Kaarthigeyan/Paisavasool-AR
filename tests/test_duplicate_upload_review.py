from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.exceptions.business_exceptions import ValidationException
from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.duplicate_upload_review_service import (
    DuplicateUploadReviewService,
)
from src.core.services.gmail_send_service import GmailSendService
from src.core.services.invoice_amendment_service import InvoiceAmendmentService
from src.core.services.invoice_diff_utils import (
    invoice_has_changes,
    normalize_invoice_from_record,
)
from src.core.services.reminder_service import ReminderService
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_item import InvoiceItem
from src.data.models.postgres.invoice_upload_batch import InvoiceUploadBatch
from src.data.models.postgres.invoice_upload_file import InvoiceUploadFile
from src.data.models.postgres.review_queue import ReviewQueue
from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.batch_repository import BatchRepository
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
from src.data.repositories.review_repository import ReviewRepository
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


def build_duplicate_review_service(db: AsyncSession) -> DuplicateUploadReviewService:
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
    amendment_service = InvoiceAmendmentService(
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
    return DuplicateUploadReviewService(
        review_repository=ReviewRepository(db),
        invoice_repository=InvoiceRepository(db),
        batch_repository=BatchRepository(db),
        amendment_service=amendment_service,
        audit_service=audit_service,
    )


@pytest.fixture
async def duplicate_review_seed(db_session: AsyncSession):
    today = date.today()
    user_id = uuid4()
    cust = Customer(
        customer_code=f"DUP-{uuid4().hex[:6]}", customer_name="Duplicate Corp"
    )
    db_session.add(cust)
    await db_session.flush()

    batch = InvoiceUploadBatch(
        file_name="dup-batch.zip",
        total_files=1,
        processed_files=1,
        success_count=0,
        failed_count=0,
        pending_review_count=1,
        status="PARTIAL_SUCCESS",
        uploaded_by=user_id,
    )
    db_session.add(batch)
    await db_session.flush()

    batch_file = InvoiceUploadFile(
        batch_id=batch.id,
        file_name="invoice-dup.pdf",
        status="PENDING_REVIEW",
        error_message='{"reason":"DUPLICATE_INVOICE"}',
    )
    db_session.add(batch_file)
    await db_session.flush()

    invoice = Invoice(
        invoice_number=f"INV-DUP-{uuid4().hex[:8]}",
        customer_id=cust.id,
        invoice_date=today - timedelta(days=10),
        due_date=today + timedelta(days=20),
        currency="INR",
        subtotal_amount=1000.0,
        tax_amount=180.0,
        total_amount=1180.0,
        outstanding_amount=1180.0,
        status="PENDING",
        batch_id=batch.id,
        current_version=2,
    )
    db_session.add(invoice)
    await db_session.flush()

    db_session.add(
        InvoiceItem(
            invoice_id=invoice.id,
            description="Widget A",
            quantity=2,
            unit_price=500.0,
            amount=1000.0,
        )
    )

    proposed_identical = {
        "invoice_number": invoice.invoice_number,
        "customer_name": cust.customer_name,
        "invoice_date": invoice.invoice_date.isoformat(),
        "due_date": invoice.due_date.isoformat(),
        "currency": "INR",
        "subtotal_amount": 1000.0,
        "tax_amount": 180.0,
        "total_amount": 1180.0,
        "invoice_items": [
            {
                "description": "Widget A",
                "quantity": 2,
                "unit_price": 500.0,
                "amount": 1000.0,
            }
        ],
    }

    proposed_changed = {
        **proposed_identical,
        "subtotal_amount": 1200.0,
        "tax_amount": 216.0,
        "total_amount": 1416.0,
        "invoice_items": [
            {
                "description": "Widget A",
                "quantity": 2,
                "unit_price": 600.0,
                "amount": 1200.0,
            }
        ],
    }

    review_identical = ReviewQueue(
        batch_id=batch.id,
        invoice_id=invoice.id,
        batch_file_id=batch_file.id,
        proposed_invoice_json=proposed_identical,
        review_reason="DUPLICATE_INVOICE",
        status="PENDING",
    )
    review_changed = ReviewQueue(
        batch_id=batch.id,
        invoice_id=invoice.id,
        batch_file_id=batch_file.id,
        proposed_invoice_json=proposed_changed,
        review_reason="DUPLICATE_INVOICE",
        status="PENDING",
    )
    db_session.add(review_identical)
    db_session.add(review_changed)
    await db_session.flush()

    return {
        "invoice": invoice,
        "batch": batch,
        "batch_file": batch_file,
        "review_identical": review_identical,
        "review_changed": review_changed,
        "user_id": user_id,
        "proposed_changed": proposed_changed,
    }


def test_invoice_has_changes_detects_amount_delta():
    current = normalize_invoice_from_record(
        {
            "subtotal_amount": 1000,
            "tax_amount": 180,
            "total_amount": 1180,
            "invoice_items": [
                {"description": "A", "quantity": 1, "unit_price": 1000, "amount": 1000}
            ],
        }
    )
    proposed = normalize_invoice_from_record(
        {
            "subtotal_amount": 1200,
            "tax_amount": 216,
            "total_amount": 1416,
            "invoice_items": [
                {"description": "A", "quantity": 1, "unit_price": 1200, "amount": 1200}
            ],
        }
    )
    assert invoice_has_changes(current, proposed) is True


def test_invoice_has_changes_false_for_identical_payloads():
    payload = {
        "subtotal_amount": 1000,
        "tax_amount": 180,
        "total_amount": 1180,
        "invoice_date": "2026-01-01",
        "due_date": "2026-02-01",
        "invoice_items": [
            {"description": "A", "quantity": 1, "unit_price": 1000, "amount": 1000}
        ],
    }
    current = normalize_invoice_from_record(payload)
    proposed = normalize_invoice_from_record(payload)
    assert invoice_has_changes(current, proposed) is False


@pytest.mark.asyncio
async def test_get_duplicate_context_reports_has_changes(
    db_session, duplicate_review_seed
):
    service = build_duplicate_review_service(db_session)
    seed = duplicate_review_seed

    identical_ctx = await service.get_duplicate_context(seed["review_identical"].id)
    assert identical_ctx["has_changes"] is False
    assert identical_ctx["current_version"] == 2

    changed_ctx = await service.get_duplicate_context(seed["review_changed"].id)
    assert changed_ctx["has_changes"] is True


@pytest.mark.asyncio
async def test_approve_duplicate_without_changes_raises(
    db_session, duplicate_review_seed
):
    service = build_duplicate_review_service(db_session)
    seed = duplicate_review_seed

    with pytest.raises(ValidationException, match="No changes detected"):
        await service.approve_duplicate(
            review_id=seed["review_identical"].id,
            user_id=seed["user_id"],
        )


@pytest.mark.asyncio
async def test_approve_duplicate_with_changes_increments_version(
    db_session, duplicate_review_seed
):
    service = build_duplicate_review_service(db_session)
    seed = duplicate_review_seed
    invoice = seed["invoice"]

    result = await service.approve_duplicate(
        review_id=seed["review_changed"].id,
        user_id=seed["user_id"],
        notes="Approved duplicate upload",
    )

    assert result["version"] == 3
    await db_session.refresh(invoice)
    assert invoice.current_version == 3
    assert float(invoice.total_amount) == 1416.0

    versions = await InvoiceVersionRepository(db_session).list_by_invoice_id(invoice.id)
    assert any(v.change_source == "UPLOAD_AMENDMENT" for v in versions)


@pytest.mark.asyncio
async def test_reject_duplicate_marks_review_and_file_failed(
    db_session, duplicate_review_seed
):
    service = build_duplicate_review_service(db_session)
    seed = duplicate_review_seed

    await service.reject_duplicate(
        review_id=seed["review_identical"].id,
        user_id=seed["user_id"],
        notes="True duplicate",
    )

    review = await ReviewRepository(db_session).get_by_id(seed["review_identical"].id)
    assert review is not None
    assert review.status == "REJECTED"

    batch_file = await BatchRepository(db_session).get_batch_file(seed["batch_file"].id)
    assert batch_file is not None
    assert batch_file.status == "FAILED"


@pytest.mark.asyncio
async def test_edit_and_apply_duplicate_persists_edited_amounts(
    db_session, duplicate_review_seed
):
    service = build_duplicate_review_service(db_session)
    seed = duplicate_review_seed
    invoice = seed["invoice"]

    edited = {
        **seed["proposed_changed"],
        "subtotal_amount": 1500.0,
        "tax_amount": 270.0,
        "total_amount": 1770.0,
        "invoice_items": [
            {
                "description": "Widget A",
                "quantity": 3,
                "unit_price": 500.0,
                "amount": 1500.0,
            }
        ],
    }

    result = await service.edit_and_apply_duplicate(
        review_id=seed["review_changed"].id,
        user_id=seed["user_id"],
        amended_invoice_json=edited,
    )

    assert result["version"] == 3
    await db_session.refresh(invoice)
    assert float(invoice.total_amount) == 1770.0
