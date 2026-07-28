from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from main import app
from src.config.settings import settings
from src.core.exceptions.business_exceptions import (
    ExtractionFailedException,
)
from src.core.services.audit_service import AuditService
from src.core.services.payment_matching_trigger_service import (
    PaymentMatchingTriggerService,
)
from src.core.services.payment_upload_service import PaymentUploadService
from src.core.services.pdf_extraction_service import PDFExtractionService
from src.data.clients.postgres_client import get_async_db
from src.data.models.postgres.audit_log import AuditLog
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_upload_batch import InvoiceUploadBatch
from src.data.models.postgres.payment_upload import PaymentUpload
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.payment_match_repository import PaymentMatchRepository
from src.data.repositories.payment_repository import PaymentRepository
from src.data.repositories.payment_upload_repository import PaymentUploadRepository

# Configure database for local testing with NullPool to prevent event loop connection issues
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
        # Rollback is automatic when exiting session.begin() context unless committed
        await session.rollback()


@pytest.fixture(autouse=True)
def override_db_dependency(db_session):
    """Automatically overrides FastAPI's get_async_db dependency with the test session."""

    async def _override_db():
        yield db_session

    app.dependency_overrides[get_async_db] = _override_db
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def mock_jwt_auth():
    """Mocks the HTTP check to the auth service made by auth_middleware selectively."""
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


# =====================================================================
# PDF EXTRACTION SERVICE TESTS
# =====================================================================


def test_pdf_extraction_success():
    """Verifies that PDFExtractionService correctly extracts text via pdfplumber mock."""
    mock_page = MagicMock()
    mock_page.extract_text.return_value = (
        "PAYMENT CONFIRMATION\nINV-1001\nAMOUNT: 500.00"
    )

    mock_pdf = MagicMock()
    mock_pdf.pages = [mock_page]

    with patch("pdfplumber.open") as mock_open:
        mock_open.return_value.__enter__.return_value = mock_pdf

        text = PDFExtractionService.extract_text(b"mock pdf bytes")
        assert "PAYMENT CONFIRMATION" in text
        assert "INV-1001" in text


def test_pdf_extraction_failure_empty():
    """Verifies empty native extraction falls through to OCR; empty OCR raises."""
    mock_page = MagicMock()
    mock_page.extract_text.return_value = ""

    mock_pdf = MagicMock()
    mock_pdf.pages = [mock_page]

    with (
        patch("pdfplumber.open") as mock_open,
        patch(
            "src.core.extractors.ocr_extractor.OCRExtractor.extract",
            return_value="",
        ) as mock_ocr,
    ):
        mock_open.return_value.__enter__.return_value = mock_pdf

        with pytest.raises(
            ExtractionFailedException, match="Failed to extract meaningful text"
        ):
            PDFExtractionService.extract_text(b"mock empty pdf")

        mock_ocr.assert_called_once()


def test_pdf_extraction_failure_malformed():
    """Verifies malformed PDF bytes raise ExtractionFailedException after OCR fails."""
    with (
        patch(
            "src.core.extractors.ocr_extractor.OCRExtractor.extract",
            side_effect=RuntimeError("OCR failed on corrupt PDF"),
        ),
        pytest.raises(ExtractionFailedException, match="OCR extraction failed"),
    ):
        PDFExtractionService.extract_text(b"invalid corrupt pdf bytes")


# =====================================================================
# REPOSITORY LAYER TESTS
# =====================================================================


async def test_repository_create_and_get(db_session: AsyncSession):
    """Verifies PaymentUploadRepository stores and retrieves records correctly."""
    repo = PaymentUploadRepository(db_session)
    user_id = uuid4()

    # Create
    record = await repo.create_payment_upload(
        file_name="payment_receipt.pdf",
        raw_text="Extracted text data",
        uploaded_by=user_id,
    )
    assert record.id is not None
    assert record.file_name == "payment_receipt.pdf"
    assert record.raw_text == "Extracted text data"
    assert record.status == "UPLOADED"
    assert record.uploaded_by == user_id
    assert not record.is_deleted

    # Get by ID
    fetched = await repo.get_by_id(record.id)
    assert fetched is not None
    assert fetched.id == record.id
    assert fetched.file_name == "payment_receipt.pdf"


async def test_repository_list_and_soft_delete(db_session: AsyncSession):
    """Verifies soft delete filtering and list pagination in the repository."""
    repo = PaymentUploadRepository(db_session)
    user_id = uuid4()

    r1 = await repo.create_payment_upload(
        file_name="p1.pdf", raw_text="text1", uploaded_by=user_id
    )
    r2 = await repo.create_payment_upload(
        file_name="p2.pdf", raw_text="text2", uploaded_by=user_id
    )

    # Verify list contains both
    all_records = await repo.list_all()
    ids = [r.id for r in all_records]
    assert r1.id in ids
    assert r2.id in ids

    # Soft Delete r1
    r1.is_deleted = True
    r1.deleted_at = datetime.now(UTC)
    r1.deleted_by = user_id
    await repo.update_payment_upload(r1)

    # Get by ID should now be None
    fetched_deleted = await repo.get_by_id(r1.id)
    assert fetched_deleted is None

    # List should only contain r2
    active_records = await repo.list_all()
    active_ids = [r.id for r in active_records]
    assert r1.id not in active_ids
    assert r2.id in active_ids


# =====================================================================
# SERVICE LAYER TESTS
# =====================================================================


async def test_service_process_upload_success(db_session: AsyncSession):
    """Tests the full upload service logic under successful circumstances."""
    repo = PaymentUploadRepository(db_session)
    audit_repo = AuditRepository(db_session)
    audit = AuditService(audit_repo)
    trigger = PaymentMatchingTriggerService(
        payment_upload_repository=repo,
        audit_service=audit,
    )

    service = PaymentUploadService(
        payment_upload_repository=repo,
        matching_trigger_service=trigger,
        audit_service=audit,
    )

    user_id = uuid4()
    pdf_text = "PAYMENT CONFIRMATION\nINV-1001"

    # Mock PDF Extraction and Celery Task Delay
    with (
        patch(
            "src.core.services.pdf_extraction_service.PDFExtractionService.extract_text"
        ) as mock_extract,
        patch(
            "src.core.services.payment_matching_trigger_service.process_payment_matching_task.delay"
        ) as mock_delay,
    ):
        mock_extract.return_value = pdf_text
        mock_delay.return_value = MagicMock(id="mock-task-id")

        payment_upload = await service.process_payment_upload(
            file_name="payment.pdf",
            pdf_bytes=b"pdf content",
            uploaded_by=user_id,
        )

        assert payment_upload.id is not None
        assert payment_upload.status in ("PROCESSING", "MATCHED")
        assert payment_upload.raw_text == pdf_text
        assert payment_upload.processing_started_at is not None

        # Verify audit log contains correct logs
        result = await db_session.execute(
            select(AuditLog).where(
                AuditLog.entity_id == payment_upload.id,
                AuditLog.entity_type == "PaymentUpload",
            )
        )
        logs = result.scalars().all()
        actions = [log.action for log in logs]

        assert "PAYMENT_UPLOAD_CREATED" in actions
        assert "PAYMENT_UPLOAD_PROCESSING" in actions
        assert "PAYMENT_MATCHING_TRIGGERED" in actions


async def test_service_process_upload_with_raw_text_skips_extraction(
    db_session: AsyncSession,
):
    """Pre-extracted raw_text bypasses PDFExtractionService (unified upload gateway)."""
    repo = PaymentUploadRepository(db_session)
    audit = AuditService(AuditRepository(db_session))
    trigger = PaymentMatchingTriggerService(
        payment_upload_repository=repo,
        audit_service=audit,
    )

    service = PaymentUploadService(
        payment_upload_repository=repo,
        matching_trigger_service=trigger,
        audit_service=audit,
    )

    user_id = uuid4()
    pre_extracted = "UTR123456789\nAmount received: INR 5000.00"

    with (
        patch(
            "src.core.services.pdf_extraction_service.PDFExtractionService.extract_text"
        ) as mock_extract,
        patch(
            "src.core.services.payment_matching_trigger_service.process_payment_matching_task.delay"
        ) as mock_delay,
    ):
        mock_delay.return_value = MagicMock(id="mock-task-id")

        payment_upload = await service.process_payment_upload(
            file_name="remittance.pdf",
            raw_text=pre_extracted,
            uploaded_by=user_id,
        )

        mock_extract.assert_not_called()
        assert payment_upload.raw_text == pre_extracted
        assert payment_upload.status in ("PROCESSING", "MATCHED")


async def test_service_process_upload_requires_pdf_or_raw_text(
    db_session: AsyncSession,
):
    """process_payment_upload raises when neither pdf_bytes nor raw_text is supplied."""
    audit = AuditService(AuditRepository(db_session))
    service = PaymentUploadService(
        payment_upload_repository=PaymentUploadRepository(db_session),
        matching_trigger_service=PaymentMatchingTriggerService(
            payment_upload_repository=PaymentUploadRepository(db_session),
            audit_service=audit,
        ),
        audit_service=audit,
    )

    with pytest.raises(ValueError, match="Either pdf_bytes or raw_text"):
        await service.process_payment_upload(
            file_name="missing.pdf",
            uploaded_by=uuid4(),
        )


async def test_service_process_upload_trigger_failure_rollback(
    db_session: AsyncSession,
):
    """Verifies that if matching trigger service fails, the entire transaction rolls back."""
    repo = PaymentUploadRepository(db_session)
    audit_repo = AuditRepository(db_session)
    audit = AuditService(audit_repo)
    trigger_fail = PaymentMatchingTriggerService(
        payment_upload_repository=repo,
        audit_service=audit,
    )

    async def mock_fail_trigger(*args, **kwargs):
        raise RuntimeError("Workflow agent connection failed")

    trigger_fail.trigger_matching_workflow = mock_fail_trigger

    service = PaymentUploadService(
        payment_upload_repository=repo,
        matching_trigger_service=trigger_fail,
        audit_service=audit,
    )

    user_id = uuid4()

    # Mock PDF extraction success
    with patch(
        "src.core.services.pdf_extraction_service.PDFExtractionService.extract_text"
    ) as mock_extract:
        mock_extract.return_value = "VALID TEXT"

        # Use begin_nested to check rollback behavior within single session transaction
        with pytest.raises(RuntimeError):
            async with db_session.begin_nested():
                await service.process_payment_upload(
                    file_name="payment_fail.pdf",
                    pdf_bytes=b"pdf content",
                    uploaded_by=user_id,
                )

        # In this session, no record with this file name should exist since nested transaction rolled back
        result = await db_session.execute(
            select(PaymentUpload).where(PaymentUpload.file_name == "payment_fail.pdf")
        )
        assert result.scalar_one_or_none() is None


# =====================================================================
# API / ROUTE INTEGRATION TESTS
# =====================================================================


async def test_api_upload_payment_success(mock_jwt_auth):
    """Integration test: API POST /payment-upload succeeds."""
    # Mock PDF extraction and service logic
    with (
        patch(
            "src.core.services.pdf_extraction_service.PDFExtractionService.extract_text"
        ) as mock_extract,
        patch(
            "src.core.services.payment_matching_trigger_service.PaymentMatchingTriggerService.trigger_matching_workflow"
        ) as mock_trigger,
    ):
        mock_extract.return_value = "PAYMENT EXTRACTED TEXT"
        mock_trigger.return_value = None

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            headers = {"Authorization": "Bearer dummy_token"}
            response = await client.post(
                "/api/v1/payment-upload",
                files={"file": ("payment.pdf", b"pdf_binary_data", "application/pdf")},
                headers=headers,
            )

            assert response.status_code == 200
            data = response.json()
            assert "upload_id" in data
            assert data["status"] == "PROCESSING"
            assert "Matching workflow started" in data["message"]


async def test_api_upload_non_pdf_fails(mock_jwt_auth):
    """Integration test: API POST /payment-upload returns 400 for non-PDF files."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = {"Authorization": "Bearer dummy_token"}
        response = await client.post(
            "/api/v1/payment-upload",
            files={"file": ("payment.txt", b"plain text data", "text/plain")},
            headers=headers,
        )
        assert response.status_code == 400
        assert "Only PDF files are supported" in response.json()["error"]["message"]


async def test_api_get_status_and_metadata(mock_jwt_auth, db_session: AsyncSession):
    """Integration test: API GET /payment-upload/{id} and GET /payment-upload/{id}/status."""
    # Insert a dummy record directly to test queries
    user_id = uuid4()
    payment_upload = PaymentUpload(
        file_name="api_test.pdf",
        raw_text="Extracted plain text metadata",
        uploaded_by=user_id,
        status="PROCESSING",
        processing_started_at=datetime.now(UTC),
    )
    db_session.add(payment_upload)
    await db_session.flush()

    upload_id_str = str(payment_upload.id)

    with patch(
        "src.core.services.payment_matching_trigger_service.PaymentMatchingTriggerService.trigger_matching_workflow"
    ) as mock_trigger:
        mock_trigger.return_value = None

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            headers = {"Authorization": "Bearer dummy_token"}

            # Test GET /payment-upload/{id}
            get_resp = await client.get(
                f"/api/v1/payment-upload/{upload_id_str}", headers=headers
            )
            assert get_resp.status_code == 200
            get_data = get_resp.json()
            assert get_data["id"] == upload_id_str
            assert get_data["file_name"] == "api_test.pdf"
            assert get_data["status"] == "PROCESSING"
            assert get_data.get("match_result") is None

            # Test GET /payment-upload/{id}/status
            status_resp = await client.get(
                f"/api/v1/payment-upload/{upload_id_str}/status", headers=headers
            )
            assert status_resp.status_code == 200
            status_data = status_resp.json()
            assert status_data["upload_id"] == upload_id_str
            assert status_data["status"] == "PROCESSING"

            # Test GET not found (404)
            random_id = str(uuid4())
            err_resp = await client.get(
                f"/api/v1/payment-upload/{random_id}", headers=headers
            )
            assert err_resp.status_code == 404
            assert "not found" in err_resp.json()["error"]["message"].lower()


async def test_repository_get_by_file_name(db_session: AsyncSession):
    """Verifies that PaymentUploadRepository.get_by_file_name correctly retrieves records."""
    repo = PaymentUploadRepository(db_session)
    user_id = uuid4()

    # Store record
    await repo.create_payment_upload(
        file_name="EMAIL_msg123",
        raw_text="Extracted text data",
        uploaded_by=user_id,
    )

    # Query record
    fetched = await repo.get_by_file_name("EMAIL_msg123")
    assert fetched is not None
    assert fetched.file_name == "EMAIL_msg123"

    # Query non-existent record
    non_existent = await repo.get_by_file_name("EMAIL_not_exist")
    assert non_existent is None


async def test_service_create_upload_email_success(db_session: AsyncSession):
    """Verifies that create_upload emits email-specific audit events when file name starts with EMAIL_."""
    repo = PaymentUploadRepository(db_session)
    audit_repo = AuditRepository(db_session)
    audit = AuditService(audit_repo)
    trigger = PaymentMatchingTriggerService(
        payment_upload_repository=repo,
        audit_service=audit,
    )

    service = PaymentUploadService(
        payment_upload_repository=repo,
        matching_trigger_service=trigger,
        audit_service=audit,
    )

    # Mock trigger
    with patch.object(
        trigger, "trigger_matching_workflow", new_callable=AsyncMock
    ) as mock_trigger:
        payment_upload = await service.create_upload(
            raw_text="Payment of INR 1000 against INV-1001",
            file_name="EMAIL_test_msg_id",
        )

        assert payment_upload.id is not None
        assert payment_upload.status in ("PROCESSING", "MATCHED")
        assert payment_upload.file_name == "EMAIL_test_msg_id"

        # Verify matching workflow triggered
        mock_trigger.assert_called_once()

        # Verify correct email audit events
        result = await db_session.execute(
            select(AuditLog).where(
                AuditLog.entity_id == payment_upload.id,
                AuditLog.entity_type == "PaymentUpload",
            )
        )
        logs = result.scalars().all()
        actions = [log.action for log in logs]

        assert "PAYMENT_EMAIL_QUALIFIED" in actions
        assert "PAYMENT_UPLOAD_PROCESSING" in actions
        assert "PAYMENT_EMAIL_PROCESSED" in actions
        assert "PAYMENT_UPLOAD_CREATED" not in actions
        assert "PAYMENT_MATCHING_TRIGGERED" not in actions


async def test_service_get_match_result_null_while_processing(db_session: AsyncSession):
    """match_result is None until a payment record exists for the upload."""
    upload_repo = PaymentUploadRepository(db_session)
    audit = AuditService(AuditRepository(db_session))
    trigger = PaymentMatchingTriggerService(
        payment_upload_repository=upload_repo,
        audit_service=audit,
    )
    service = PaymentUploadService(
        payment_upload_repository=upload_repo,
        matching_trigger_service=trigger,
        audit_service=audit,
        payment_repository=PaymentRepository(db_session),
        payment_match_repository=PaymentMatchRepository(db_session),
    )

    upload = await upload_repo.create_payment_upload(
        file_name="processing.pdf",
        raw_text="pending match",
        uploaded_by=uuid4(),
    )
    upload.status = "PROCESSING"
    await upload_repo.update_payment_upload(upload)

    assert await service.get_match_result(upload.id) is None


async def test_api_get_upload_includes_match_result(
    mock_jwt_auth, db_session: AsyncSession
):
    """GET /payment-upload/{id} returns invoice allocations after settlement."""
    customer = Customer(
        customer_code=f"CUST-MR-{uuid4().hex[:8]}",
        customer_name="Match Result Corp",
    )
    db_session.add(customer)
    await db_session.flush()

    batch = InvoiceUploadBatch(
        file_name="batch.zip",
        total_files=1,
        processed_files=1,
        success_count=1,
        failed_count=0,
        status="COMPLETED",
        uploaded_by=uuid4(),
    )
    db_session.add(batch)
    await db_session.flush()

    invoice_number = f"INV-MR-{uuid4().hex[:6].upper()}"
    invoice = Invoice(
        invoice_number=invoice_number,
        customer_id=customer.id,
        invoice_date=date.today() - timedelta(days=5),
        due_date=date.today() + timedelta(days=25),
        currency="INR",
        subtotal_amount=5000.00,
        tax_amount=0.0,
        total_amount=5000.00,
        outstanding_amount=0.0,
        status="PAID",
        batch_id=batch.id,
    )
    db_session.add(invoice)
    await db_session.flush()

    upload = PaymentUpload(
        file_name="matched_receipt.pdf",
        raw_text="Payment against invoice",
        uploaded_by=uuid4(),
        status="MATCHED",
        processing_started_at=datetime.now(UTC),
        processing_completed_at=datetime.now(UTC),
    )
    db_session.add(upload)
    await db_session.flush()

    payment_repo = PaymentRepository(db_session)
    payment = await payment_repo.create_payment(
        payment_upload_id=upload.id,
        customer_name_original="Match Result Corp",
        payment_amount=5000.00,
        payment_date=date.today(),
        payment_reference="UTR-MR-001",
        customer_id=customer.id,
        status="SETTLED",
    )

    match_repo = PaymentMatchRepository(db_session)
    await match_repo.create_match(
        payment_id=payment.id,
        invoice_id=invoice.id,
        matched_amount=5000.00,
        confidence_score=100.0,
        match_type="EXACT",
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = {"Authorization": "Bearer dummy_token"}
        response = await client.get(
            f"/api/v1/payment-upload/{upload.id}", headers=headers
        )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "MATCHED"
    assert data["match_result"] is not None
    match_result = data["match_result"]
    assert match_result["payment_id"] == str(payment.id)
    assert match_result["customer_name"] == "Match Result Corp"
    assert match_result["payment_reference"] == "UTR-MR-001"
    assert match_result["payment_amount"] == 5000.0
    assert match_result["allocated_amount"] == 5000.0
    assert match_result["credit_amount"] is None
    assert len(match_result["allocations"]) == 1
    allocation = match_result["allocations"][0]
    assert allocation["invoice_id"] == str(invoice.id)
    assert allocation["invoice_number"] == invoice_number
    assert allocation["allocated_amount"] == 5000.0
    assert allocation["match_type"] == "EXACT"
