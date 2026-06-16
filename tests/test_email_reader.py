import base64
import json
from unittest.mock import ANY, AsyncMock, MagicMock, patch
from uuid import UUID

import pytest

from src.config.settings import Settings
from src.core.services.email_reader_service import EmailReaderService
from src.data.models.postgres.payment_upload import PaymentUpload


@pytest.fixture
def mock_settings():
    return Settings(
        DB_ASYNC_URL="postgresql+asyncpg://paisavasool:paisavasool@localhost:5432/paisavasool",
        DB_SYNC_URL="postgresql+psycopg2://paisavasool:paisavasool@localhost:5432/paisavasool",
        SECRET_KEY="testsecret",
        GMAIL_CLIENT_ID="test-client-id",
        GMAIL_CLIENT_SECRET="test-client-secret",
        GMAIL_TOKEN_JSON=json.dumps(
            {
                "token": "mock-token",
                "refresh_token": "mock-refresh-token",
                "token_uri": "https://oauth2.googleapis.com/token",
                "client_id": "test-client-id",
                "client_secret": "test-client-secret",
                "scopes": [
                    "https://www.googleapis.com/auth/gmail.readonly",
                    "https://www.googleapis.com/auth/gmail.send",
                    "https://www.googleapis.com/auth/gmail.modify",
                ],
                "expiry": "2030-06-16T12:00:00Z",
            }
        ),
        GMAIL_TOKEN_PATH="token.json",
        EMAIL_POLLING_INTERVAL_SECONDS=300,
        EMAIL_POLLING_ENABLED=True,
    )


@pytest.fixture
def mock_payment_upload_service():
    service = MagicMock()
    service.payment_upload_repository = AsyncMock()
    service.create_upload = AsyncMock()
    return service


@patch("src.core.services.email_reader_service.os.path.exists", return_value=False)
@patch("src.core.services.email_reader_service.build")
def test_get_gmail_service_from_json(
    mock_build, mock_exists, mock_settings, mock_payment_upload_service
):
    """Verifies that the service constructs a credentials instance from token JSON."""
    email_reader = EmailReaderService(mock_payment_upload_service, mock_settings)
    service = email_reader._get_gmail_service()
    assert service is not None
    mock_build.assert_called_once_with("gmail", "v1", credentials=ANY)


@pytest.mark.asyncio
@patch("src.core.services.email_reader_service.build")
async def test_process_unread_emails_no_messages(
    mock_build, mock_settings, mock_payment_upload_service
):
    """Verifies scanner handles empty inbox gracefully."""
    mock_gmail = MagicMock()
    mock_gmail.users().messages().list().execute.return_value = {"messages": []}
    mock_build.return_value = mock_gmail

    email_reader = EmailReaderService(mock_payment_upload_service, mock_settings)
    with patch.object(email_reader, "_get_gmail_service", return_value=mock_gmail):
        await email_reader.process_unread_emails()

    mock_payment_upload_service.create_upload.assert_not_called()


@pytest.mark.asyncio
@patch("src.core.services.email_reader_service.AsyncSessionLocal")
async def test_process_unread_emails_duplicate_protection(
    mock_session_local, mock_settings, mock_payment_upload_service
):
    """Verifies reader logs duplicate event and skips duplicate message ingestion."""
    mock_gmail = MagicMock()
    mock_gmail.users().messages().list().execute.return_value = {
        "messages": [{"id": "msg123"}]
    }
    mock_gmail.users().messages().batchModify().execute.return_value = {}

    # Mock duplicate check to return an existing PaymentUpload
    mock_db = AsyncMock()
    mock_session_local.return_value.__aenter__.return_value = mock_db

    existing_record = PaymentUpload(id=UUID("00000000-0000-0000-0000-000000000123"))

    email_reader = EmailReaderService(mock_payment_upload_service, mock_settings)
    with (
        patch.object(email_reader, "_get_gmail_service", return_value=mock_gmail),
        patch(
            "src.data.repositories.payment_upload_repository.PaymentUploadRepository.get_by_file_name",
            new_callable=AsyncMock,
        ) as mock_get_by_file,
        patch(
            "src.core.services.audit_service.AuditService.log_event",
            new_callable=AsyncMock,
        ) as mock_log_event,
    ):
        mock_get_by_file.return_value = existing_record
        await email_reader.process_unread_emails()

        # Verify duplicate check occurred
        mock_get_by_file.assert_called_once_with("EMAIL_msg123")

        # Verify both RECEIVED and DUPLICATE events are logged
        mock_log_event.assert_any_call(
            action="PAYMENT_EMAIL_RECEIVED",
            entity_type="PaymentEmail",
            entity_id=ANY,
            user_id=ANY,
            metadata={"message_id": "msg123"},
        )
        mock_log_event.assert_any_call(
            action="PAYMENT_EMAIL_DUPLICATE",
            entity_type="PaymentEmail",
            entity_id=ANY,
            user_id=ANY,
            metadata={"message_id": "msg123"},
        )

        # Verify Gmail was marked read
        mock_gmail.users().messages().batchModify.assert_any_call(
            userId="me", body={"ids": ["msg123"], "removeLabelIds": ["UNREAD"]}
        )

        # Verify creation did not execute
        mock_payment_upload_service.create_upload.assert_not_called()


@pytest.mark.asyncio
@patch("src.core.services.email_reader_service.AsyncSessionLocal")
async def test_process_unread_emails_qualified_body_only(
    mock_session_local, mock_settings, mock_payment_upload_service
):
    """Verifies that payment-related email body is qualified, ingested, and processed."""
    mock_gmail = MagicMock()
    mock_gmail.users().messages().list().execute.return_value = {
        "messages": [{"id": "msg_qualified"}]
    }
    mock_gmail.users().messages().batchModify().execute.return_value = {}

    # Subject contains "payment" -> qualified
    email_body = "We made payment of INR 10000 against INV-1001"
    body_data = base64.urlsafe_b64encode(email_body.encode("UTF-8")).decode("UTF-8")
    mock_gmail.users().messages().get().execute.return_value = {
        "id": "msg_qualified",
        "payload": {
            "mimeType": "text/plain",
            "headers": [{"name": "Subject", "value": "Payment Confirmation"}],
            "body": {"data": body_data},
        },
    }

    mock_db = AsyncMock()
    mock_session_local.return_value.__aenter__.return_value = mock_db

    email_reader = EmailReaderService(mock_payment_upload_service, mock_settings)
    with (
        patch.object(email_reader, "_get_gmail_service", return_value=mock_gmail),
        patch(
            "src.data.repositories.payment_upload_repository.PaymentUploadRepository.get_by_file_name",
            new_callable=AsyncMock,
        ) as mock_get_by_file,
        patch(
            "src.core.services.payment_upload_service.PaymentUploadService.create_upload",
            new_callable=AsyncMock,
        ) as mock_create_upload,
        patch(
            "src.core.services.audit_service.AuditService.log_event",
            new_callable=AsyncMock,
        ) as mock_log_event,
    ):
        mock_get_by_file.return_value = None
        await email_reader.process_unread_emails()

        # Verify RECEIVED logged
        mock_log_event.assert_any_call(
            action="PAYMENT_EMAIL_RECEIVED",
            entity_type="PaymentEmail",
            entity_id=ANY,
            user_id=ANY,
            metadata={"message_id": "msg_qualified"},
        )

        # Verify upload is created
        mock_create_upload.assert_called_once()
        args, kwargs = mock_create_upload.call_args
        assert kwargs["raw_text"] == email_body
        assert kwargs["file_name"] == "EMAIL_msg_qualified"

        # Verify DB transaction committed (once for RECEIVED, once for create_upload)
        assert mock_db.commit.call_count == 2

        # Verify marked read
        mock_gmail.users().messages().batchModify.assert_any_call(
            userId="me", body={"ids": ["msg_qualified"], "removeLabelIds": ["UNREAD"]}
        )


@pytest.mark.asyncio
@patch("src.core.services.email_reader_service.AsyncSessionLocal")
async def test_process_unread_emails_rejected(
    mock_session_local, mock_settings, mock_payment_upload_service
):
    """Verifies that non-payment emails are rejected, logged, and marked read without upload creation."""
    mock_gmail = MagicMock()
    mock_gmail.users().messages().list().execute.return_value = {
        "messages": [{"id": "msg_rejected"}]
    }
    mock_gmail.users().messages().batchModify().execute.return_value = {}

    # Non-payment subject and body
    body_data = base64.urlsafe_b64encode(b"Hi, can we reschedule the meeting?").decode(
        "UTF-8"
    )
    mock_gmail.users().messages().get().execute.return_value = {
        "id": "msg_rejected",
        "payload": {
            "mimeType": "text/plain",
            "headers": [{"name": "Subject", "value": "Meeting request"}],
            "body": {"data": body_data},
        },
    }

    mock_db = AsyncMock()
    mock_session_local.return_value.__aenter__.return_value = mock_db

    email_reader = EmailReaderService(mock_payment_upload_service, mock_settings)
    with (
        patch.object(email_reader, "_get_gmail_service", return_value=mock_gmail),
        patch(
            "src.data.repositories.payment_upload_repository.PaymentUploadRepository.get_by_file_name",
            new_callable=AsyncMock,
        ) as mock_get_by_file,
        patch(
            "src.core.services.payment_upload_service.PaymentUploadService.create_upload",
            new_callable=AsyncMock,
        ) as mock_create_upload,
        patch(
            "src.core.services.audit_service.AuditService.log_event",
            new_callable=AsyncMock,
        ) as mock_log_event,
    ):
        mock_get_by_file.return_value = None
        await email_reader.process_unread_emails()

        # Verify RECEIVED and REJECTED logged
        mock_log_event.assert_any_call(
            action="PAYMENT_EMAIL_RECEIVED",
            entity_type="PaymentEmail",
            entity_id=ANY,
            user_id=ANY,
            metadata={"message_id": "msg_rejected"},
        )
        mock_log_event.assert_any_call(
            action="PAYMENT_EMAIL_REJECTED",
            entity_type="PaymentEmail",
            entity_id=ANY,
            user_id=ANY,
            metadata={"reason": "NOT_PAYMENT_RELATED", "message_id": "msg_rejected"},
        )

        # Verify upload is NOT created
        mock_create_upload.assert_not_called()

        # Verify Gmail marked read (rejected email marked read to avoid infinite loop)
        mock_gmail.users().messages().batchModify.assert_any_call(
            userId="me", body={"ids": ["msg_rejected"], "removeLabelIds": ["UNREAD"]}
        )


@pytest.mark.asyncio
@patch("src.core.services.email_reader_service.AsyncSessionLocal")
async def test_process_unread_emails_gmail_api_error(
    mock_session_local, mock_settings, mock_payment_upload_service
):
    """Verifies that a Gmail API error is logged as FAILED and email remains unread."""
    mock_gmail = MagicMock()
    mock_gmail.users().messages().list().execute.return_value = {
        "messages": [{"id": "msg_api_err"}]
    }
    # Force get message to raise Gmail exception
    mock_gmail.users().messages().get().execute.side_effect = RuntimeError(
        "Gmail API rate limit exceeded"
    )

    mock_db = AsyncMock()
    mock_session_local.return_value.__aenter__.return_value = mock_db

    email_reader = EmailReaderService(mock_payment_upload_service, mock_settings)
    with (
        patch.object(email_reader, "_get_gmail_service", return_value=mock_gmail),
        patch(
            "src.data.repositories.payment_upload_repository.PaymentUploadRepository.get_by_file_name",
            new_callable=AsyncMock,
        ) as mock_get_by_file,
        patch(
            "src.core.services.payment_upload_service.PaymentUploadService.create_upload",
            new_callable=AsyncMock,
        ) as mock_create_upload,
        patch(
            "src.core.services.audit_service.AuditService.log_event",
            new_callable=AsyncMock,
        ) as mock_log_event,
    ):
        mock_get_by_file.return_value = None
        await email_reader.process_unread_emails()

        # Verify FAILED is logged with GMAIL_API_ERROR
        mock_log_event.assert_any_call(
            action="PAYMENT_EMAIL_FAILED",
            entity_type="PaymentEmail",
            entity_id=ANY,
            user_id=ANY,
            metadata={
                "failure_reason": "GMAIL_API_ERROR",
                "message_id": "msg_api_err",
                "error": "Gmail API rate limit exceeded",
            },
        )

        # Verify upload is NOT created
        mock_create_upload.assert_not_called()
        # Verify Gmail was NOT marked read
        mock_gmail.users().messages().batchModify.assert_not_called()


@pytest.mark.asyncio
@patch("src.core.services.email_reader_service.AsyncSessionLocal")
async def test_process_unread_emails_attachment_download_failure(
    mock_session_local, mock_settings, mock_payment_upload_service
):
    """Verifies that an attachment download failure logs FAILED and leaves message unread."""
    mock_gmail = MagicMock()
    mock_gmail.users().messages().list().execute.return_value = {
        "messages": [{"id": "msg_download_err"}]
    }

    # MIME structure with PDF attachment
    mock_gmail.users().messages().get().execute.return_value = {
        "id": "msg_download_err",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [{"name": "Subject", "value": "Payment Info"}],
            "parts": [
                {
                    "mimeType": "application/pdf",
                    "filename": "invoice.pdf",
                    "body": {"attachmentId": "att123"},
                }
            ],
        },
    }
    # Force attachment download fail
    mock_gmail.users().messages().attachments().get().execute.side_effect = (
        RuntimeError("Network error downloading attachment")
    )

    mock_db = AsyncMock()
    mock_session_local.return_value.__aenter__.return_value = mock_db

    email_reader = EmailReaderService(mock_payment_upload_service, mock_settings)
    with (
        patch.object(email_reader, "_get_gmail_service", return_value=mock_gmail),
        patch(
            "src.data.repositories.payment_upload_repository.PaymentUploadRepository.get_by_file_name",
            new_callable=AsyncMock,
        ) as mock_get_by_file,
        patch(
            "src.core.services.payment_upload_service.PaymentUploadService.create_upload",
            new_callable=AsyncMock,
        ),
        patch(
            "src.core.services.audit_service.AuditService.log_event",
            new_callable=AsyncMock,
        ) as mock_log_event,
    ):
        mock_get_by_file.return_value = None
        await email_reader.process_unread_emails()

        # Verify FAILED is logged with ATTACHMENT_DOWNLOAD_FAILED
        mock_log_event.assert_any_call(
            action="PAYMENT_EMAIL_FAILED",
            entity_type="PaymentEmail",
            entity_id=ANY,
            user_id=ANY,
            metadata={
                "failure_reason": "ATTACHMENT_DOWNLOAD_FAILED",
                "message_id": "msg_download_err",
                "error": "ATTACHMENT_DOWNLOAD_FAILED: Network error downloading attachment",
            },
        )

        # Verify Gmail was NOT marked read
        mock_gmail.users().messages().batchModify.assert_not_called()


@pytest.mark.asyncio
@patch("src.core.services.email_reader_service.AsyncSessionLocal")
async def test_process_unread_emails_pdf_extraction_failure(
    mock_session_local, mock_settings, mock_payment_upload_service
):
    """Verifies that a PDF extraction failure logs FAILED and leaves message unread."""
    mock_gmail = MagicMock()
    mock_gmail.users().messages().list().execute.return_value = {
        "messages": [{"id": "msg_extract_err"}]
    }

    mock_gmail.users().messages().get().execute.return_value = {
        "id": "msg_extract_err",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [{"name": "Subject", "value": "Payment receipt"}],
            "parts": [
                {
                    "mimeType": "application/pdf",
                    "filename": "payment.pdf",
                    "body": {"attachmentId": "att123"},
                }
            ],
        },
    }
    mock_gmail.users().messages().attachments().get().execute.return_value = {
        "data": base64.urlsafe_b64encode(b"corrupt pdf data").decode("UTF-8")
    }

    mock_db = AsyncMock()
    mock_session_local.return_value.__aenter__.return_value = mock_db

    email_reader = EmailReaderService(mock_payment_upload_service, mock_settings)
    with (
        patch.object(email_reader, "_get_gmail_service", return_value=mock_gmail),
        patch(
            "src.data.repositories.payment_upload_repository.PaymentUploadRepository.get_by_file_name",
            new_callable=AsyncMock,
        ) as mock_get_by_file,
        patch(
            "src.core.services.pdf_extraction_service.PDFExtractionService.extract_text",
            side_effect=ValueError("Corrupt PDF"),
        ),
        patch(
            "src.core.services.payment_upload_service.PaymentUploadService.create_upload",
            new_callable=AsyncMock,
        ),
        patch(
            "src.core.services.audit_service.AuditService.log_event",
            new_callable=AsyncMock,
        ) as mock_log_event,
    ):
        mock_get_by_file.return_value = None
        await email_reader.process_unread_emails()

        # Verify FAILED is logged with PDF_EXTRACTION_FAILED
        mock_log_event.assert_any_call(
            action="PAYMENT_EMAIL_FAILED",
            entity_type="PaymentEmail",
            entity_id=ANY,
            user_id=ANY,
            metadata={
                "failure_reason": "PDF_EXTRACTION_FAILED",
                "message_id": "msg_extract_err",
                "error": "PDF_EXTRACTION_FAILED: Corrupt PDF",
            },
        )

        # Verify Gmail was NOT marked read
        mock_gmail.users().messages().batchModify.assert_not_called()


@pytest.mark.asyncio
@patch("src.core.services.email_reader_service.AsyncSessionLocal")
async def test_process_unread_emails_matching_trigger_failure(
    mock_session_local, mock_settings, mock_payment_upload_service
):
    """Verifies that a matching trigger exception is logged as FAILED and rolls back transaction."""
    mock_gmail = MagicMock()
    mock_gmail.users().messages().list().execute.return_value = {
        "messages": [{"id": "msg_matching_fail"}]
    }

    body_data = base64.urlsafe_b64encode(b"Payment reference SBIN456").decode("UTF-8")
    mock_gmail.users().messages().get().execute.return_value = {
        "id": "msg_matching_fail",
        "payload": {
            "mimeType": "text/plain",
            "headers": [{"name": "Subject", "value": "Payment Confirmation"}],
            "body": {"data": body_data},
        },
    }

    mock_db = AsyncMock()
    mock_session_local.return_value.__aenter__.return_value = mock_db

    email_reader = EmailReaderService(mock_payment_upload_service, mock_settings)
    with (
        patch.object(email_reader, "_get_gmail_service", return_value=mock_gmail),
        patch(
            "src.data.repositories.payment_upload_repository.PaymentUploadRepository.get_by_file_name",
            new_callable=AsyncMock,
        ) as mock_get_by_file,
        patch(
            "src.core.services.payment_upload_service.PaymentUploadService.create_upload",
            side_effect=ValueError("matching workflow failed"),
        ),
        patch(
            "src.core.services.audit_service.AuditService.log_event",
            new_callable=AsyncMock,
        ) as mock_log_event,
    ):
        mock_get_by_file.return_value = None
        await email_reader.process_unread_emails()

        # Verify DB transaction rolled back
        mock_db.rollback.assert_called_once()

        # Verify FAILED is logged in a separate transaction with MATCHING_TRIGGER_FAILED
        mock_log_event.assert_any_call(
            action="PAYMENT_EMAIL_FAILED",
            entity_type="PaymentEmail",
            entity_id=ANY,
            user_id=ANY,
            metadata={
                "failure_reason": "MATCHING_TRIGGER_FAILED",
                "message_id": "msg_matching_fail",
                "error": "matching workflow failed",
            },
        )

        # Verify Gmail was NOT marked read
        mock_gmail.users().messages().batchModify.assert_not_called()
