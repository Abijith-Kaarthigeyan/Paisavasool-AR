from datetime import UTC, date, datetime, timedelta
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from main import app
from src.config.settings import settings
from src.core.exceptions.business_exceptions import ValidationException
from src.core.services.audit_service import AuditService
from src.core.services.confidence_service import ConfidenceService
from src.core.services.fuzzy_matching_service import FuzzyMatchingService
from src.core.services.invoice_domain_service import InvoiceDomainService
from src.core.services.settlement_service import SettlementService
from src.core.services.validation_service import ValidationService
from src.data.clients.postgres_client import get_async_db
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.customer_alias import CustomerAlias
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_upload_batch import InvoiceUploadBatch
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.customer_credit_repository import CustomerCreditRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.matching_decision_repository import (
    MatchingDecisionRepository,
)
from src.data.repositories.payment_match_repository import PaymentMatchRepository
from src.data.repositories.payment_repository import PaymentRepository
from src.data.repositories.payment_review_queue_repository import (
    PaymentReviewQueueRepository,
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


@pytest.fixture(autouse=True)
def override_db_dependency(db_session):
    """Overrides DB dependency."""

    async def _override_db():
        yield db_session

    app.dependency_overrides[get_async_db] = _override_db
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def mock_jwt_auth():
    """Mocks authorization middleware check."""
    import httpx

    original_get = httpx.AsyncClient.get

    mock_me_response = MagicMock()
    mock_me_response.status_code = 200
    mock_me_response.json.return_value = {
        "id": "00000000-0000-0000-0000-000000000001",
        "email": "finance@paisavasool.com",
        "role": {"role_name": "FINANCE_MANAGER"},
        "is_active": True,
    }

    async def mock_get_impl(self, url, *args, **kwargs):
        if str(url).startswith(settings.AUTH_SERVICE_URL):
            return mock_me_response
        return await original_get(self, url, *args, **kwargs)

    with patch("httpx.AsyncClient.get", new=mock_get_impl):
        yield


@pytest.fixture
async def seed_data(db_session: AsyncSession):
    """Seeds a customer, customer alias, batch, and outstanding invoices."""
    # 1. Customer
    cust = Customer(
        customer_code="CUST-000999",
        customer_name="ACME INDUSTRIAL CORP",
    )
    db_session.add(cust)
    await db_session.flush()

    # 2. Customer Alias
    alias = CustomerAlias(
        customer_id=cust.id,
        alias_name="ACME",
    )
    db_session.add(alias)

    # 3. Batch
    batch = InvoiceUploadBatch(
        file_name="invoice_batch.zip",
        total_files=1,
        processed_files=1,
        success_count=1,
        failed_count=0,
        status="COMPLETED",
        uploaded_by=uuid4(),
    )
    db_session.add(batch)
    await db_session.flush()

    # 4. Invoices (Various dates for priority routing checks)
    today = date.today()

    # Overdue invoice (INV-001)
    inv_overdue = Invoice(
        invoice_number="INV-001",
        customer_id=cust.id,
        invoice_date=today - timedelta(days=40),
        due_date=today - timedelta(days=10),
        currency="INR",
        subtotal_amount=10000.00,
        tax_amount=0.0,
        total_amount=10000.00,
        outstanding_amount=10000.00,
        status="PENDING",
        batch_id=batch.id,
    )

    # Future Invoice 1 (INV-002, due in 20 days)
    inv_future1 = Invoice(
        invoice_number="INV-002",
        customer_id=cust.id,
        invoice_date=today - timedelta(days=10),
        due_date=today + timedelta(days=20),
        currency="INR",
        subtotal_amount=20000.00,
        tax_amount=0.0,
        total_amount=20000.00,
        outstanding_amount=20000.00,
        status="PENDING",
        batch_id=batch.id,
    )

    # Future Invoice 2 (INV-003, due in 10 days)
    inv_future2 = Invoice(
        invoice_number="INV-003",
        customer_id=cust.id,
        invoice_date=today - timedelta(days=15),
        due_date=today + timedelta(days=10),
        currency="INR",
        subtotal_amount=15000.00,
        tax_amount=0.0,
        total_amount=15000.00,
        outstanding_amount=15000.00,
        status="PENDING",
        batch_id=batch.id,
    )

    db_session.add_all([inv_overdue, inv_future1, inv_future2])
    await db_session.flush()

    return {
        "customer": cust,
        "alias": alias,
        "batch": batch,
        "invoices": {
            "overdue": inv_overdue,
            "future1": inv_future1,
            "future2": inv_future2,
        },
    }


# =====================================================================
# UNIT TESTS
# =====================================================================


def test_validate_payment_valid():
    """Verify validate_payment accepts a correct payload."""
    payment_data = {
        "payment_amount": 1000.00,
        "customer_name": "ACME CORP",
        "invoice_ids": ["INV-001"],
    }
    # Should not raise exception
    ValidationService.validate_payment(payment_data)


def test_validate_payment_invalid_amount():
    """Verify validation fails if payment amount is zero or negative."""
    payment_data = {
        "payment_amount": -100.00,
        "customer_name": "ACME",
    }
    with pytest.raises(ValidationException) as exc_info:
        ValidationService.validate_payment(payment_data)
    assert "greater than 0" in str(exc_info.value)


def test_validate_payment_missing_identity():
    """Verify validation fails if both customer name and invoice IDs are missing."""
    payment_data = {
        "payment_amount": 1000.00,
        "customer_name": "",
        "invoice_ids": [],
    }
    with pytest.raises(ValidationException) as exc_info:
        ValidationService.validate_payment(payment_data)
    assert "Either customer name or invoice IDs" in str(exc_info.value)


def test_validate_payment_mismatched_allocations():
    """Verify validation fails if sum of explicit allocations != payment amount."""
    payment_data = {
        "payment_amount": 1000.00,
        "customer_name": "ACME",
        "invoice_ids": ["INV-001", "INV-002"],
        "allocations": [
            {"invoice_id": "INV-001", "amount": 400.00},
            {"invoice_id": "INV-002", "amount": 500.00},  # Total = 900, payment = 1000
        ],
    }
    with pytest.raises(ValidationException) as exc_info:
        ValidationService.validate_payment(payment_data)
    assert "does not equal payment amount" in str(exc_info.value)


def test_fuzzy_matching_customer():
    """Verify FuzzyMatchingService matches customer names and aliases correctly."""
    candidates = [
        {
            "customer_id": "cust-1",
            "customer_name": "ACME PRODUCTS CORP",
            "aliases": ["ACME"],
        },
        {"customer_id": "cust-2", "customer_name": "BREAD CO LLC", "aliases": []},
    ]

    # Exact name match
    res1 = FuzzyMatchingService.fuzzy_match_customer(
        extracted_customer_name="ACME PRODUCTS CORP",
        candidates=candidates,
    )
    assert res1["candidate_customer_id"] == "cust-1"
    assert res1["customer_score"] == 100.0

    # Alias match
    res2 = FuzzyMatchingService.fuzzy_match_customer(
        extracted_customer_name="ACME",
        candidates=candidates,
    )
    assert res2["candidate_customer_id"] == "cust-1"
    assert res2["customer_score"] == 100.0


def test_confidence_service():
    """Verify ConfidenceService calculates combined confidence and assigns statuses."""
    # Invoice ids present
    res = ConfidenceService.evaluate_confidence(
        invoice_ids_exist=True,
        invoice_score=100.0,
        customer_score=90.0,
    )
    # 100 * 0.7 + 90 * 0.3 = 97%
    assert res["confidence"] == 97.0
    assert res["decision_status"] == "AUTO_APPROVED"

    # Invoice ids absent
    res_no_inv = ConfidenceService.evaluate_confidence(
        invoice_ids_exist=False,
        customer_score=85.0,
    )
    assert res_no_inv["confidence"] == 85.0
    assert res_no_inv["decision_status"] == "REVIEW_REQUIRED"


@pytest.mark.asyncio
async def test_matching_service_with_placeholder_customer(
    db_session: AsyncSession, seed_data
):
    """Verify that placeholder customer names are skipped to allow matching via fallback."""
    from src.core.services.matching_service import MatchingService
    from src.data.repositories.customer_alias_repository import CustomerAliasRepository
    from src.data.repositories.customer_repository import CustomerRepository
    from src.data.repositories.invoice_repository import InvoiceRepository

    invoice_repo = InvoiceRepository(db_session)
    customer_repo = CustomerRepository(db_session)
    alias_repo = CustomerAliasRepository(db_session)
    matching_service = MatchingService(invoice_repo, customer_repo, alias_repo)

    # 1. Seed the UNKNOWN CUSTOMER
    unk_cust = Customer(
        customer_code="CUST-000000",
        customer_name="UNKNOWN CUSTOMER",
    )
    db_session.add(unk_cust)
    await db_session.flush()

    # Invoices INV-002 and INV-003 belong to ACME (seeded in seed_data)
    # 2. Call find_exact_matches with customer_name="UNKNOWN CUSTOMER"
    result = await matching_service.find_exact_matches(
        customer_name="UNKNOWN CUSTOMER", invoice_ids=["INV-002", "INV-003"]
    )

    # It should successfully match to the ACME customer since "UNKNOWN CUSTOMER" is a placeholder
    assert result["status"] == "MATCH_FOUND"
    assert result["matched_customer_id"] == seed_data["customer"].id
    assert len(result["matched_invoice_ids"]) == 2


# =====================================================================
# INTEGRATION TESTS
# =====================================================================


async def test_greedy_priority_settlement(db_session: AsyncSession, seed_data):
    """Verifies that SettlementService applies priority allocation correctly."""
    customer = seed_data["customer"]
    payment_repo = PaymentRepository(db_session)
    invoice_repo = InvoiceRepository(db_session)
    payment_match_repo = PaymentMatchRepository(db_session)
    customer_credit_repo = CustomerCreditRepository(db_session)
    matching_decision_repo = MatchingDecisionRepository(db_session)
    invoice_domain_service = InvoiceDomainService(invoice_repo)
    audit_repo = AuditRepository(db_session)
    audit_service = AuditService(audit_repo)

    settlement = SettlementService(
        payment_repository=payment_repo,
        invoice_repository=invoice_repo,
        payment_match_repository=payment_match_repo,
        customer_credit_repository=customer_credit_repo,
        matching_decision_repository=matching_decision_repo,
        invoice_domain_service=invoice_domain_service,
        audit_service=audit_service,
    )

    # 1. Create a Payment upload and payment
    upload_repo = PaymentUploadRepository(db_session)
    upload = await upload_repo.create_payment_upload(
        file_name="payment_receipt.pdf",
        raw_text="Payment check",
        uploaded_by=uuid4(),
    )
    payment = await payment_repo.create_payment(
        payment_upload_id=upload.id,
        customer_name_original="ACME",
        payment_amount=35000.00,  # Should pay INV-001 (10k), INV-003 (15k), and PARTIALLY pay INV-002 (10k)
        payment_date=date.today(),
        customer_id=customer.id,
    )

    # 2. Trigger Settle Payment
    summary = await settlement.settle_payment(
        payment_id=payment.id,
        resolved_customer_id=customer.id,
    )

    assert summary["status"] == "SETTLED"
    assert summary["allocated_amount"] == 35000.00
    assert summary["credit_amount"] == 0.0

    # 3. Assert invoice balances
    inv_overdue = await invoice_repo.get_by_id(seed_data["invoices"]["overdue"].id)
    inv_future1 = await invoice_repo.get_by_id(seed_data["invoices"]["future1"].id)
    inv_future2 = await invoice_repo.get_by_id(seed_data["invoices"]["future2"].id)

    # Overdue INV-001 (10000) -> PAID
    assert inv_overdue.status == "PAID"
    assert float(inv_overdue.outstanding_amount) == 0.0

    # Earliest future INV-003 (15000) -> PAID
    assert inv_future2.status == "PAID"
    assert float(inv_future2.outstanding_amount) == 0.0

    # INV-002 (20000) -> PARTIALLY_PAID (applied 10k, outstanding remains 10k)
    assert inv_future1.status == "PARTIALLY_PAID"
    assert float(inv_future1.outstanding_amount) == 10000.00


async def test_overpayment_generates_customer_credit(
    db_session: AsyncSession, seed_data
):
    """Verifies that excess payment amount triggers customer credit generation."""
    customer = seed_data["customer"]
    payment_repo = PaymentRepository(db_session)
    invoice_repo = InvoiceRepository(db_session)
    payment_match_repo = PaymentMatchRepository(db_session)
    customer_credit_repo = CustomerCreditRepository(db_session)
    matching_decision_repo = MatchingDecisionRepository(db_session)
    invoice_domain_service = InvoiceDomainService(invoice_repo)
    audit_repo = AuditRepository(db_session)
    audit_service = AuditService(audit_repo)

    settlement = SettlementService(
        payment_repository=payment_repo,
        invoice_repository=invoice_repo,
        payment_match_repository=payment_match_repo,
        customer_credit_repository=customer_credit_repo,
        matching_decision_repository=matching_decision_repo,
        invoice_domain_service=invoice_domain_service,
        audit_service=audit_service,
    )

    upload_repo = PaymentUploadRepository(db_session)
    upload = await upload_repo.create_payment_upload(
        file_name="payment_receipt.pdf",
        raw_text="Payment check",
        uploaded_by=uuid4(),
    )
    # Total outstanding invoices = 10k + 20k + 15k = 45k
    # Payment = 50k. Remaining 5k should become credit.
    payment = await payment_repo.create_payment(
        payment_upload_id=upload.id,
        customer_name_original="ACME",
        payment_amount=50000.00,
        payment_date=date.today(),
        customer_id=customer.id,
    )

    summary = await settlement.settle_payment(
        payment_id=payment.id,
        resolved_customer_id=customer.id,
    )

    assert summary["allocated_amount"] == 45000.00
    assert summary["credit_amount"] == 5000.00
    assert summary["customer_credit_id"] is not None

    # Verify credit is in database
    credits = await customer_credit_repo.get_credits_by_customer_id(customer.id)
    assert len(credits) == 1
    assert float(credits[0].credit_amount) == 5000.00
    assert credits[0].status == "AVAILABLE"


# =====================================================================
# API LAYER INTEGRATION TESTS
# =====================================================================


async def test_api_payment_review_workflow(
    mock_jwt_auth, db_session: AsyncSession, seed_data
):
    """Integration test: lists pending reviews, approves match, rejects match."""
    customer = seed_data["customer"]
    payment_repo = PaymentRepository(db_session)
    upload_repo = PaymentUploadRepository(db_session)

    upload = await upload_repo.create_payment_upload(
        file_name="api_test.pdf",
        raw_text="Receipt",
        uploaded_by=uuid4(),
    )
    payment = await payment_repo.create_payment(
        payment_upload_id=upload.id,
        customer_name_original="ACME EXTRA INC",
        payment_amount=10000.00,
        payment_date=date.today(),
        status="REVIEW_REQUIRED",
    )

    # Insert a review queue record
    review_repo = PaymentReviewQueueRepository(db_session)
    review_item = await review_repo.create_review_item(
        payment_id=payment.id,
        review_reason="Fuzzy match needed",
        confidence=88.5,
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = {"Authorization": "Bearer dummy_token"}

        # 1. GET /api/v1/payment-reviews
        get_resp = await client.get("/api/v1/payment-reviews", headers=headers)
        assert get_resp.status_code == 200
        items = get_resp.json()
        assert len(items) >= 1
        assert any(item["id"] == str(review_item.id) for item in items)

        # 2. GET /api/v1/payments/{id}
        pay_resp = await client.get(
            f"/api/v1/payments/{str(payment.id)}", headers=headers
        )
        assert pay_resp.status_code == 200
        pay_data = pay_resp.json()
        assert pay_data["customer_name_original"] == "ACME EXTRA INC"
        assert pay_data["payment_amount"] == 10000.00

        # 3. POST /api/v1/payment-reviews/{id}/approve
        # We manually approve the payment and resolve it to customer
        approve_payload = {
            "resolved_customer_id": str(customer.id),
        }
        app_resp = await client.post(
            f"/api/v1/payment-reviews/{str(review_item.id)}/approve",
            json=approve_payload,
            headers=headers,
        )
        assert app_resp.status_code == 200
        app_data = app_resp.json()
        assert app_data["status"] == "SETTLED"
        assert app_data["allocated_amount"] == 10000.00

        # Verify review queue item is updated
        updated_review = await review_repo.get_by_id(review_item.id)
        assert updated_review.status == "APPROVED"

        # Verify payment status in database is now SETTLED
        updated_payment = await payment_repo.get_by_id(payment.id)
        assert updated_payment.status == "SETTLED"


async def test_api_customers_filter_by_code(
    mock_jwt_auth, db_session: AsyncSession, seed_data
):
    """Integration test: queries customers with customer_code filter."""
    customer = seed_data["customer"]

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = {"Authorization": "Bearer dummy_token"}

        # 1. GET /api/v1/customers?customer_code=CUST-000999
        resp1 = await client.get(
            f"/api/v1/customers?customer_code={customer.customer_code}",
            headers=headers,
        )
        assert resp1.status_code == 200
        items1 = resp1.json()
        assert len(items1) == 1
        assert items1[0]["id"] == str(customer.id)
        assert items1[0]["customer_code"] == customer.customer_code

        # 2. GET /api/v1/customers?customer_code=CUST-INVALID
        resp2 = await client.get(
            "/api/v1/customers?customer_code=CUST-INVALID",
            headers=headers,
        )
        assert resp2.status_code == 200
        items2 = resp2.json()
        assert len(items2) == 0


async def test_api_search_payment_by_reference(
    mock_jwt_auth, db_session: AsyncSession, seed_data
):
    """Integration test: verifies that searching by payment reference returns the latest matching payment."""
    payment_repo = PaymentRepository(db_session)
    upload_repo = PaymentUploadRepository(db_session)

    upload = await upload_repo.create_payment_upload(
        file_name="ref_test.pdf",
        raw_text="Receipt with reference",
        uploaded_by=uuid4(),
    )

    ref_num = "TEST_REF_123"

    # Create two payments with the same reference number and different created_at
    payment1 = await payment_repo.create_payment(
        payment_upload_id=upload.id,
        customer_name_original="ACME OLDER",
        payment_amount=5000.00,
        payment_date=date.today(),
        status="PROCESSING",
        payment_reference=ref_num,
    )
    payment1.created_at = datetime.now(UTC) - timedelta(seconds=10)

    payment2 = await payment_repo.create_payment(
        payment_upload_id=upload.id,
        customer_name_original="ACME NEWER",
        payment_amount=6000.00,
        payment_date=date.today(),
        status="PROCESSING",
        payment_reference=ref_num,
    )
    payment2.created_at = datetime.now(UTC)
    await db_session.flush()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = {"Authorization": "Bearer dummy_token"}

        # GET /api/v1/payments/search/reference?reference=TEST_REF_123
        resp = await client.get(
            f"/api/v1/payments/search/reference?reference={ref_num}", headers=headers
        )
        assert resp.status_code == 200
        pay_data = resp.json()
        assert pay_data["payment_reference"] == ref_num
        # Should return the latest one (payment2)
        assert pay_data["id"] == str(payment2.id)
        assert pay_data["customer_name_original"] == "ACME NEWER"
        assert pay_data["payment_amount"] == 6000.00


@pytest.mark.asyncio
async def test_workflow_extracts_and_stores_payment_reference(db_session: AsyncSession):
    """Verifies that PaymentMatchingWorkflow parses and stores payment reference."""
    from src.control.agents.orchestrator_agent import (
        ExtractionOutput,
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
    from src.core.services.payment_creation_service import PaymentCreationService
    from src.core.services.review_service import PaymentReviewService
    from src.core.services.settlement_service import SettlementService
    from src.data.repositories.audit_repository import AuditRepository
    from src.data.repositories.customer_alias_repository import CustomerAliasRepository
    from src.data.repositories.customer_credit_repository import (
        CustomerCreditRepository,
    )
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
    from src.data.repositories.payment_upload_repository import PaymentUploadRepository

    # 1. Create a PaymentUpload record
    upload_repo = PaymentUploadRepository(db_session)
    upload = await upload_repo.create_payment_upload(
        file_name="payment_with_ref.pdf",
        raw_text="Payment of 1000 with ref REF-123456",
        uploaded_by=uuid4(),
    )
    await db_session.flush()

    # 2. Setup repos & services
    payment_repo = PaymentRepository(db_session)
    payment_match_repo = PaymentMatchRepository(db_session)
    customer_credit_repo = CustomerCreditRepository(db_session)
    matching_decision_repo = MatchingDecisionRepository(db_session)
    customer_repo = CustomerRepository(db_session)
    customer_alias_repo = CustomerAliasRepository(db_session)
    invoice_repo = InvoiceRepository(db_session)
    payment_review_repo = PaymentReviewQueueRepository(db_session)
    audit_repo = AuditRepository(db_session)

    payment_creation_service = PaymentCreationService(payment_repo)
    matching_service = MatchingService(invoice_repo, customer_repo, customer_alias_repo)
    candidate_search_service = CandidateSearchService(invoice_repo, customer_repo)
    fuzzy_matching_service = FuzzyMatchingService()
    confidence_service = ConfidenceService()
    auto_approval_service = AutoApprovalService(matching_decision_repo)
    invoice_domain_service = InvoiceDomainService(invoice_repo)
    audit_service = AuditService(audit_repo)
    settlement_service = SettlementService(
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
        payment_upload_repository=upload_repo,
        settlement_service=settlement_service,
        audit_service=audit_service,
    )

    workflow = PaymentMatchingWorkflow(
        payment_upload_repository=upload_repo,
        payment_creation_service=payment_creation_service,
        matching_service=matching_service,
        candidate_search_service=candidate_search_service,
        fuzzy_matching_service=fuzzy_matching_service,
        confidence_service=confidence_service,
        auto_approval_service=auto_approval_service,
        review_service=review_service,
        settlement_service=settlement_service,
    )

    mock_extraction = ExtractionOutput(
        case_type="NO_INVOICE",
        customer_name="ACME",
        payment_amount=1000.00,
        payment_reference="REF-123456",
        invoice_ids=[],
        allocation_provided=False,
        allocations=[],
    )

    from unittest.mock import AsyncMock

    workflow._invoke_extraction_llm = AsyncMock(return_value=mock_extraction)

    initial_state = PaymentMatchingState(
        payment_upload_id=upload.id,
        raw_text=upload.raw_text,
    )
    final_state_dict = await workflow.graph.ainvoke(initial_state.model_dump())
    final_state = PaymentMatchingState(**final_state_dict)

    # Assertions
    assert final_state.payment_reference == "REF-123456"
    assert final_state.payment_id is not None

    # Check database
    payment_record = await payment_repo.get_by_id(final_state.payment_id)
    assert payment_record is not None
    assert payment_record.payment_reference == "REF-123456"
    assert payment_record.payment_amount == 1000.00
    assert payment_record.customer_name_original == "ACME"


def _build_payment_matching_workflow(db_session: AsyncSession):
    """Wire PaymentMatchingWorkflow dependencies for unit tests."""
    from src.control.agents.orchestrator_agent import PaymentMatchingWorkflow
    from src.core.services.auto_approval_service import AutoApprovalService
    from src.core.services.candidate_search_service import CandidateSearchService
    from src.core.services.matching_service import MatchingService
    from src.core.services.payment_creation_service import PaymentCreationService
    from src.core.services.review_service import PaymentReviewService
    from src.data.repositories.customer_alias_repository import CustomerAliasRepository
    from src.data.repositories.customer_repository import CustomerRepository

    upload_repo = PaymentUploadRepository(db_session)
    payment_repo = PaymentRepository(db_session)
    payment_match_repo = PaymentMatchRepository(db_session)
    customer_credit_repo = CustomerCreditRepository(db_session)
    matching_decision_repo = MatchingDecisionRepository(db_session)
    customer_repo = CustomerRepository(db_session)
    customer_alias_repo = CustomerAliasRepository(db_session)
    invoice_repo = InvoiceRepository(db_session)
    payment_review_repo = PaymentReviewQueueRepository(db_session)
    audit_repo = AuditRepository(db_session)

    payment_creation_service = PaymentCreationService(payment_repo)
    matching_service = MatchingService(invoice_repo, customer_repo, customer_alias_repo)
    candidate_search_service = CandidateSearchService(invoice_repo, customer_repo)
    fuzzy_matching_service = FuzzyMatchingService()
    confidence_service = ConfidenceService()
    auto_approval_service = AutoApprovalService(matching_decision_repo)
    invoice_domain_service = InvoiceDomainService(invoice_repo)
    audit_service = AuditService(audit_repo)
    settlement_service = SettlementService(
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
        payment_upload_repository=upload_repo,
        settlement_service=settlement_service,
        audit_service=audit_service,
    )
    workflow = PaymentMatchingWorkflow(
        payment_upload_repository=upload_repo,
        payment_creation_service=payment_creation_service,
        matching_service=matching_service,
        candidate_search_service=candidate_search_service,
        fuzzy_matching_service=fuzzy_matching_service,
        confidence_service=confidence_service,
        auto_approval_service=auto_approval_service,
        review_service=review_service,
        settlement_service=settlement_service,
    )
    return workflow, upload_repo, payment_repo


@pytest.mark.asyncio
async def test_workflow_rejects_duplicate_utr(db_session: AsyncSession):
    """Same UTR on a second upload must fail as DUPLICATE_PAYMENT without creating a payment."""
    from unittest.mock import AsyncMock

    from sqlalchemy import func, select

    from src.control.agents.orchestrator_agent import (
        ExtractionOutput,
        PaymentMatchingState,
    )
    from src.data.models.postgres.payment import Payment

    workflow, upload_repo, payment_repo = _build_payment_matching_workflow(db_session)

    existing_upload = await upload_repo.create_payment_upload(
        file_name="first_payment.pdf",
        raw_text="First payment UTR ABC123",
        uploaded_by=uuid4(),
    )
    existing_payment = await payment_repo.create_payment(
        payment_upload_id=existing_upload.id,
        customer_name_original="ACME",
        payment_amount=1000.00,
        payment_date=date.today(),
        payment_reference="ABC123",
        status="PROCESSING",
    )
    await db_session.flush()

    duplicate_upload = await upload_repo.create_payment_upload(
        file_name="duplicate_payment.pdf",
        raw_text="Duplicate payment UTR ABC123",
        uploaded_by=uuid4(),
    )
    duplicate_upload.status = "PROCESSING"
    await db_session.flush()

    workflow._invoke_extraction_llm = AsyncMock(
        return_value=ExtractionOutput(
            case_type="NO_INVOICE",
            customer_name="ACME",
            payment_amount=1000.00,
            payment_reference="ABC123",
            invoice_ids=[],
            allocation_provided=False,
            allocations=[],
        )
    )

    final_state_dict = await workflow.graph.ainvoke(
        PaymentMatchingState(
            payment_upload_id=duplicate_upload.id,
            raw_text=duplicate_upload.raw_text,
        ).model_dump()
    )
    final_state = PaymentMatchingState(**final_state_dict)

    assert final_state.payment_status == "FAILED"
    assert final_state.payment_id is None
    assert final_state.error_message is not None
    assert "DUPLICATE_PAYMENT" in final_state.error_message
    assert "previous payment" in final_state.error_message
    assert str(existing_payment.id) not in final_state.error_message

    refreshed_upload = await upload_repo.get_by_id(duplicate_upload.id)
    assert refreshed_upload is not None
    assert refreshed_upload.status == "FAILED"
    assert refreshed_upload.error_message is not None
    assert "DUPLICATE_PAYMENT" in refreshed_upload.error_message

    payment_count = await db_session.scalar(
        select(func.count())
        .select_from(Payment)
        .where(
            Payment.payment_upload_id == duplicate_upload.id,
            Payment.is_deleted.is_(False),
        )
    )
    assert payment_count == 0


@pytest.mark.asyncio
async def test_workflow_rejects_duplicate_utr_case_insensitive(
    db_session: AsyncSession,
):
    """UTR duplicate check is case- and whitespace-insensitive."""
    from unittest.mock import AsyncMock

    from src.control.agents.orchestrator_agent import (
        ExtractionOutput,
        PaymentMatchingState,
    )

    workflow, upload_repo, payment_repo = _build_payment_matching_workflow(db_session)

    existing_upload = await upload_repo.create_payment_upload(
        file_name="first_utr.pdf",
        raw_text="Payment with UTR",
        uploaded_by=uuid4(),
    )
    await payment_repo.create_payment(
        payment_upload_id=existing_upload.id,
        customer_name_original="ACME",
        payment_amount=500.00,
        payment_date=date.today(),
        payment_reference="ABC123",
        status="SETTLED",
    )
    await db_session.flush()

    duplicate_upload = await upload_repo.create_payment_upload(
        file_name="dup_utr_case.pdf",
        raw_text="Payment with lowercase UTR",
        uploaded_by=uuid4(),
    )
    duplicate_upload.status = "PROCESSING"
    await db_session.flush()

    workflow._invoke_extraction_llm = AsyncMock(
        return_value=ExtractionOutput(
            case_type="NO_INVOICE",
            customer_name="ACME",
            payment_amount=500.00,
            payment_reference=" abc123 ",
            invoice_ids=[],
            allocation_provided=False,
            allocations=[],
        )
    )

    final_state_dict = await workflow.graph.ainvoke(
        PaymentMatchingState(
            payment_upload_id=duplicate_upload.id,
            raw_text=duplicate_upload.raw_text,
        ).model_dump()
    )
    final_state = PaymentMatchingState(**final_state_dict)

    assert final_state.payment_status == "FAILED"
    assert final_state.payment_id is None
    assert final_state.error_message is not None
    assert "DUPLICATE_PAYMENT" in final_state.error_message
    assert final_state.payment_reference == "ABC123"

    refreshed_upload = await upload_repo.get_by_id(duplicate_upload.id)
    assert refreshed_upload is not None
    assert refreshed_upload.status == "FAILED"
    assert "DUPLICATE_PAYMENT" in (refreshed_upload.error_message or "")


@pytest.mark.asyncio
async def test_dispute_resolution_restores_invoice_status(
    db_session: AsyncSession, seed_data
):
    """Verify that resolving a dispute correctly reverts the invoice status based on due date and outstanding amount."""
    from unittest.mock import AsyncMock

    from src.core.services.collection_activity_service import CollectionActivityService
    from src.core.services.dispute_integration import DisputeIntegrationService
    from src.data.models.postgres.collection_case import CollectionCase
    from src.data.repositories.collection_activity_repository import (
        CollectionActivityRepository,
    )
    from src.data.repositories.collection_case_repository import (
        CollectionCaseRepository,
    )

    invoice = seed_data["invoices"][
        "overdue"
    ]  # INV-001 (total = 10000, outstanding = 10000, due date in the past)
    invoice.status = "PENDING"
    await db_session.flush()

    case_repo = CollectionCaseRepository(db_session)
    # Create an active collection case for this invoice
    case = CollectionCase(
        invoice_id=invoice.id,
        customer_id=seed_data["customer"].id,
        outstanding_amount_snapshot=10000.0,
        aging_bucket="0-30",
        priority="LOW",
        status="OPEN",
    )
    db_session.add(case)
    await db_session.flush()

    activity_repo = CollectionActivityRepository(db_session)
    activity_service = CollectionActivityService(activity_repo)

    reminder_service = AsyncMock()

    dispute_service = DisputeIntegrationService(
        case_repo=case_repo,
        activity_service=activity_service,
        reminder_service=reminder_service,
    )

    # 1. Flag dispute
    await dispute_service.flag_dispute(invoice.id, datetime.now(UTC))
    assert invoice.status == "DISPUTED"
    assert case.status == "DISPUTED"

    # 2. Resolve dispute (should revert to OVERDUE because due date is in the past)
    await dispute_service.resolve_dispute(invoice.id, datetime.now(UTC))
    assert invoice.status == "OVERDUE"
    assert case.status == "IN_PROGRESS"
