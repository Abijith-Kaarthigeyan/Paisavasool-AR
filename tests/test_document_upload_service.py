import io
import zipfile
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from main import app
from src.config.settings import settings
from src.core.services.document_upload_service import DocumentUploadService
from src.data.clients.postgres_client import get_async_db
from src.data.repositories.document_upload_repository import DocumentUploadRepository
from src.schemas.document_upload import (
    DocumentClassificationSchema,
    DocumentUploadFileConfirmation,
    DocumentUploadFileResponse,
    DocumentUploadIngestResponse,
    DocumentUploadSessionResponse,
)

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


@pytest.fixture
def mock_jwt_auth():
    original_get = httpx.AsyncClient.get

    mock_me_response = MagicMock()
    mock_me_response.status_code = 200
    mock_me_response.json.return_value = {
        "id": "00000000-0000-0000-0000-000000000001",
        "email": "finance@paisavasool.com",
        "role": {"role_name": "FINANCE_ASSOCIATE"},
        "is_active": True,
    }

    async def mock_get_impl(self, url, *args, **kwargs):
        if str(url).startswith(settings.AUTH_SERVICE_URL):
            return mock_me_response
        return await original_get(self, url, *args, **kwargs)

    with patch("httpx.AsyncClient.get", new=mock_get_impl):
        yield


def _make_zip(*files: tuple[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, data in files:
            zf.writestr(name, data)
    return buffer.getvalue()


def _classification(
    document_type: str, confidence: float
) -> DocumentClassificationSchema:
    return DocumentClassificationSchema(
        document_type=document_type,
        confidence=confidence,
        reasoning=[f"mock {document_type} classification"],
    )


@pytest.fixture
def mock_classifier() -> AsyncMock:
    classifier = AsyncMock()
    classifier.classify = AsyncMock(return_value=_classification("INVOICE", 92.0))
    return classifier


@pytest.fixture
def mock_batch_service() -> AsyncMock:
    batch = AsyncMock()
    batch.create_upload_batch = AsyncMock(return_value=uuid4())
    batch.process_batch_async = AsyncMock()
    return batch


@pytest.fixture
def mock_po_batch_service() -> AsyncMock:
    po_batch = AsyncMock()
    po_batch.create_upload_batch = AsyncMock(return_value=uuid4())
    po_batch.process_batch_async = AsyncMock()
    return po_batch


@pytest.fixture
def mock_grn_batch_service() -> AsyncMock:
    grn_batch = AsyncMock()
    grn_batch.create_upload_batch = AsyncMock(return_value=uuid4())
    grn_batch.process_batch_async = AsyncMock()
    return grn_batch


@pytest.fixture
def mock_payment_service() -> AsyncMock:
    payment = AsyncMock()
    upload = MagicMock()
    upload.id = uuid4()
    payment.process_payment_upload = AsyncMock(return_value=upload)
    return payment


@pytest.fixture
def document_upload_service(
    db_session: AsyncSession,
    mock_classifier: AsyncMock,
    mock_batch_service: AsyncMock,
    mock_po_batch_service: AsyncMock,
    mock_grn_batch_service: AsyncMock,
    mock_payment_service: AsyncMock,
) -> DocumentUploadService:
    return DocumentUploadService(
        document_upload_repository=DocumentUploadRepository(db_session),
        batch_service=mock_batch_service,
        po_batch_service=mock_po_batch_service,
        payment_upload_service=mock_payment_service,
        grn_batch_service=mock_grn_batch_service,
        classification_agent=mock_classifier,
    )


@pytest.mark.asyncio
async def test_ingest_zip_splits_and_classifies_each_pdf(
    document_upload_service: DocumentUploadService,
    mock_classifier: AsyncMock,
) -> None:
    mock_classifier.classify = AsyncMock(
        side_effect=[
            _classification("INVOICE", 90.0),
            _classification("PAYMENT", 88.0),
        ]
    )

    zip_bytes = _make_zip(
        ("inv_01.pdf", b"pdf-invoice"),
        ("utr.pdf", b"pdf-payment"),
    )

    with patch(
        "src.core.services.document_upload_service.PDFExtractionService.extract_text",
        side_effect=["invoice text", "payment text"],
    ):
        result = await document_upload_service.ingest(
            file_name="mixed.zip",
            file_bytes=zip_bytes,
            uploaded_by=uuid4(),
        )

    assert len(result.files) == 2
    assert result.requires_confirmation is False
    assert all(f.status == "READY" for f in result.files)
    assert mock_classifier.classify.await_count == 2


@pytest.mark.asyncio
async def test_ingest_low_confidence_requires_confirmation(
    document_upload_service: DocumentUploadService,
    mock_classifier: AsyncMock,
) -> None:
    mock_classifier.classify = AsyncMock(return_value=_classification("INVOICE", 55.0))

    with patch(
        "src.core.services.document_upload_service.PDFExtractionService.extract_text",
        return_value="ambiguous document text",
    ):
        result = await document_upload_service.ingest(
            file_name="ambiguous.pdf",
            file_bytes=b"pdf-bytes",
            uploaded_by=uuid4(),
        )

    assert result.requires_confirmation is True
    assert result.files[0].status == "PENDING_CONFIRMATION"
    assert result.files[0].confirmed_type is None


@pytest.mark.asyncio
async def test_confirm_routing_routes_invoices_and_payments(
    document_upload_service: DocumentUploadService,
    mock_classifier: AsyncMock,
    mock_batch_service: AsyncMock,
    mock_payment_service: AsyncMock,
) -> None:
    batch_id = uuid4()
    payment_id = uuid4()
    mock_batch_service.create_upload_batch = AsyncMock(return_value=batch_id)
    payment_upload = MagicMock()
    payment_upload.id = payment_id
    mock_payment_service.process_payment_upload = AsyncMock(return_value=payment_upload)

    mock_classifier.classify = AsyncMock(
        side_effect=[
            _classification("INVOICE", 55.0),
            _classification("PAYMENT", 55.0),
        ]
    )

    with patch(
        "src.core.services.document_upload_service.PDFExtractionService.extract_text",
        side_effect=["invoice text", "UTR payment text"],
    ):
        ingest = await document_upload_service.ingest(
            file_name="mixed.zip",
            file_bytes=_make_zip(
                ("inv_low.pdf", b"inv"),
                ("pay_low.pdf", b"pay"),
            ),
            uploaded_by=uuid4(),
        )

    confirmations = [
        DocumentUploadFileConfirmation(
            file_id=f.id,
            document_type="INVOICE" if f.file_name == "inv_low.pdf" else "PAYMENT",
        )
        for f in ingest.files
    ]

    with patch(
        "src.core.services.document_upload_service.asyncio.create_task"
    ) as mock_create_task:
        mock_create_task.return_value = MagicMock()
        routed = await document_upload_service.confirm_routing(
            session_id=ingest.session_id,
            confirmations=confirmations,
        )

    mock_batch_service.create_upload_batch.assert_awaited_once()
    mock_payment_service.process_payment_upload.assert_awaited_once()
    payment_call = mock_payment_service.process_payment_upload.await_args
    assert payment_call.kwargs["raw_text"] == "UTR payment text"
    assert payment_call.kwargs.get("pdf_bytes") == b"pay"

    routed_invoice = next(f for f in routed.files if f.file_name == "inv_low.pdf")
    routed_payment = next(f for f in routed.files if f.file_name == "pay_low.pdf")
    assert routed_invoice.status == "ROUTED"
    assert routed_invoice.target_type == "INVOICE_BATCH"
    assert routed_invoice.target_id == batch_id
    assert routed_payment.status == "ROUTED"
    assert routed_payment.target_type == "PAYMENT_UPLOAD"
    assert routed_payment.target_id == payment_id


@pytest.mark.asyncio
async def test_confirm_routing_routes_purchase_orders(
    document_upload_service: DocumentUploadService,
    mock_classifier: AsyncMock,
    mock_po_batch_service: AsyncMock,
) -> None:
    po_batch_id = uuid4()
    mock_po_batch_service.create_upload_batch = AsyncMock(return_value=po_batch_id)
    mock_classifier.classify = AsyncMock(
        return_value=_classification("PURCHASE_ORDER", 55.0)
    )

    with patch(
        "src.core.services.document_upload_service.PDFExtractionService.extract_text",
        return_value="Purchase Order PO-4521",
    ):
        ingest = await document_upload_service.ingest(
            file_name="po_low.pdf",
            file_bytes=b"pdf-bytes",
            uploaded_by=uuid4(),
        )

    confirmations = [
        DocumentUploadFileConfirmation(
            file_id=ingest.files[0].id,
            document_type="PURCHASE_ORDER",
        )
    ]

    with patch(
        "src.core.services.document_upload_service.asyncio.create_task"
    ) as mock_create_task:
        mock_create_task.return_value = MagicMock()
        routed = await document_upload_service.confirm_routing(
            session_id=ingest.session_id,
            confirmations=confirmations,
        )

    mock_po_batch_service.create_upload_batch.assert_awaited_once()
    routed_po = routed.files[0]
    assert routed_po.status == "ROUTED"
    assert routed_po.target_type == "PO_BATCH"
    assert routed_po.target_id == po_batch_id


@pytest.mark.asyncio
async def test_confirm_routing_routes_grns(
    document_upload_service: DocumentUploadService,
    mock_classifier: AsyncMock,
    mock_grn_batch_service: AsyncMock,
) -> None:
    grn_batch_id = uuid4()
    mock_grn_batch_service.create_upload_batch = AsyncMock(return_value=grn_batch_id)
    mock_classifier.classify = AsyncMock(
        return_value=_classification("GRN", 55.0)
    )

    with patch(
        "src.core.services.document_upload_service.PDFExtractionService.extract_text",
        return_value="Goods Receipt Note GRN-1001 PO-4521",
    ):
        ingest = await document_upload_service.ingest(
            file_name="grn_low.pdf",
            file_bytes=b"pdf-bytes",
            uploaded_by=uuid4(),
        )

    confirmations = [
        DocumentUploadFileConfirmation(
            file_id=ingest.files[0].id,
            document_type="GRN",
        )
    ]

    with patch(
        "src.core.services.document_upload_service.asyncio.create_task"
    ) as mock_create_task:
        mock_create_task.return_value = MagicMock()
        routed = await document_upload_service.confirm_routing(
            session_id=ingest.session_id,
            confirmations=confirmations,
        )

    mock_grn_batch_service.create_upload_batch.assert_awaited_once()
    routed_grn = routed.files[0]
    assert routed_grn.status == "ROUTED"
    assert routed_grn.target_type == "GRN_BATCH"
    assert routed_grn.target_id == grn_batch_id


@pytest.mark.asyncio
async def test_api_document_upload_ingest_and_confirm(mock_jwt_auth) -> None:
    session_id = uuid4()
    file_id = uuid4()
    now = datetime.now(UTC)

    ingest_response = DocumentUploadIngestResponse(
        session_id=session_id,
        status="AWAITING_CONFIRMATION",
        requires_confirmation=True,
        files=[
            DocumentUploadFileResponse(
                id=file_id,
                file_name="doc.pdf",
                predicted_type="INVOICE",
                confirmed_type=None,
                confidence=60.0,
                reasoning=["uncertain"],
                status="PENDING_CONFIRMATION",
                target_type=None,
                target_id=None,
                error_message=None,
                created_at=now,
                updated_at=now,
            )
        ],
    )

    confirm_response = DocumentUploadSessionResponse(
        id=session_id,
        source_file_name="doc.pdf",
        uploaded_by=UUID("00000000-0000-0000-0000-000000000001"),
        status="COMPLETED",
        files=[],
        created_at=now,
        updated_at=now,
    )

    mock_service = AsyncMock()
    mock_service.ingest = AsyncMock(return_value=ingest_response)
    mock_service.get_session_status = AsyncMock(return_value=confirm_response)
    mock_service.confirm_routing = AsyncMock(return_value=confirm_response)

    from src.api.rest.dependencies import get_document_upload_service

    app.dependency_overrides[get_document_upload_service] = lambda: mock_service

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            headers = {"Authorization": "Bearer dummy_token"}

            upload_resp = await client.post(
                "/api/v1/document-upload",
                files={"file": ("doc.pdf", b"pdf-data", "application/pdf")},
                headers=headers,
            )
            assert upload_resp.status_code == 200
            upload_data = upload_resp.json()
            assert upload_data["session_id"] == str(session_id)
            assert upload_data["requires_confirmation"] is True

            status_resp = await client.get(
                f"/api/v1/document-upload/sessions/{session_id}",
                headers=headers,
            )
            assert status_resp.status_code == 200
            assert status_resp.json()["status"] == "COMPLETED"

            confirm_resp = await client.post(
                f"/api/v1/document-upload/sessions/{session_id}/confirm",
                json={
                    "confirmations": [
                        {"file_id": str(file_id), "document_type": "INVOICE"}
                    ]
                },
                headers=headers,
            )
            assert confirm_resp.status_code == 200
            mock_service.confirm_routing.assert_awaited_once()
    finally:
        app.dependency_overrides.pop(get_document_upload_service, None)


@pytest.mark.asyncio
async def test_api_document_upload_rejects_non_pdf_zip(mock_jwt_auth) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = {"Authorization": "Bearer dummy_token"}
        response = await client.post(
            "/api/v1/document-upload",
            files={"file": ("notes.txt", b"plain text", "text/plain")},
            headers=headers,
        )
        assert response.status_code == 400
        assert (
            "Only PDF and ZIP files are supported"
            in response.json()["error"]["message"]
        )
