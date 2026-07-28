import base64
import pathlib
import sys
from typing import Any
from unittest.mock import ANY, AsyncMock, MagicMock, patch
from uuid import UUID

import pytest
from jose import jwt
from langchain_core.runnables import RunnableLambda

from src.core.exceptions.business_exceptions import BusinessException
from src.core.services.email_classification_agent import EmailIntakeClassificationAgent
from src.core.services.email_intake_service import EmailIntakeService
from src.core.services.raw_content_builder import RawContentBuilder
from src.core.services.routing_service import SYSTEM_USER_ID, RoutingService
from src.data.models.postgres.email_intake import EmailIntake
from src.handlers.http_clients.dispute_service.dispute_service_client import (
    DisputeServiceClient,
)
from src.schemas.email_intake import (
    EmailIntakeManualActionRequest,
    EmailIntakeResponseSchema,
)


def make_fake_runnable(response: Any = None, raise_err: bool = False) -> RunnableLambda:
    """Helper to construct a valid LangChain RunnableLambda to mock chains."""

    async def fake_func(*args: Any, **kwargs: Any) -> Any:
        if raise_err:
            raise RuntimeError("Fake LLM Error")
        return response

    return RunnableLambda(fake_func)


# --- 1. RawContentBuilder Tests ---
def test_raw_content_builder_format() -> None:
    """Verifies that the content builder formats content correctly."""
    result = RawContentBuilder.build(
        subject="Invoice Query",
        body="There is a pricing mismatch.",
        attachment_text="ATTACHMENT 1:\nInvoice 101 has wrong tax rate.",
    )
    expected = (
        "SUBJECT:\nInvoice Query\n\n"
        "EMAIL BODY:\nThere is a pricing mismatch.\n\n"
        "ATTACHMENT CONTENT:\nATTACHMENT 1:\nInvoice 101 has wrong tax rate."
    )
    assert result == expected


# --- 2. Classification Agent Tests ---
@pytest.mark.asyncio
@patch("src.core.services.email_classification_agent.ChatOpenAI")
async def test_classification_agent_openrouter_success(
    mock_chat_openai: MagicMock,
) -> None:
    """Verifies classification agent succeeds using primary OpenRouter model."""
    fake_runnable = make_fake_runnable(
        response=EmailIntakeResponseSchema(
            document_type="DISPUTE",
            confidence=95.0,
            reasoning=["invoice query detected"],
        )
    )
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = fake_runnable
    mock_chat_openai.return_value = mock_llm

    # Setup settings to enable OpenRouter
    with patch(
        "src.core.services.email_classification_agent.settings"
    ) as mock_settings:
        mock_settings.OPENROUTER_API_KEY = "sk-or-v1-testkey"
        mock_settings.GEMINI_API_KEY = "gemini-key"
        mock_settings.GEMINI_MODEL_NAME = "gemini-2.5-flash"

        agent = EmailIntakeClassificationAgent()
        res = await agent.classify("test content")

        assert res.document_type == "DISPUTE"
        assert res.confidence == 95.0
        assert "invoice query detected" in res.reasoning
        mock_chat_openai.assert_called_once_with(
            openai_api_base="https://openrouter.ai/api/v1",
            openai_api_key="sk-or-v1-testkey",
            model="google/gemini-2.5-flash",
            max_tokens=500,
            temperature=0.0,
        )


@pytest.mark.asyncio
@patch("src.core.services.email_classification_agent.ChatGoogleGenerativeAI")
@patch("src.core.services.email_classification_agent.ChatOpenAI")
async def test_classification_agent_openrouter_fails_gemini_fallback(
    mock_chat_openai: MagicMock, mock_chat_gemini: MagicMock
) -> None:
    """Verifies agent falls back to direct Gemini when all OpenRouter models fail."""
    # OpenRouter throws exception
    fake_runnable_or = make_fake_runnable(raise_err=True)
    mock_llm_or = MagicMock()
    mock_llm_or.with_structured_output.return_value = fake_runnable_or
    mock_chat_openai.return_value = mock_llm_or

    # Direct Gemini succeeds
    fake_runnable_gem = make_fake_runnable(
        response=EmailIntakeResponseSchema(
            document_type="PAYMENT",
            confidence=98.0,
            reasoning=["receipt advice found"],
        )
    )
    mock_llm_gem = MagicMock()
    mock_llm_gem.with_structured_output.return_value = fake_runnable_gem
    mock_chat_gemini.return_value = mock_llm_gem

    with patch(
        "src.core.services.email_classification_agent.settings"
    ) as mock_settings:
        mock_settings.OPENROUTER_API_KEY = "sk-or-v1-testkey"
        mock_settings.GEMINI_API_KEY = "gemini-key"
        mock_settings.GEMINI_MODEL_NAME = "gemini-2.5-flash"

        agent = EmailIntakeClassificationAgent()
        res = await agent.classify("test content")

        assert res.document_type == "PAYMENT"
        assert res.confidence == 98.0
        assert (
            mock_chat_openai.call_count == 3
        )  # Tried gemini, deepseek, and qwen on OpenRouter
        mock_chat_gemini.assert_called_once_with(
            google_api_key="gemini-key",
            model="gemini-2.5-flash",
            temperature=0.0,
        )


@pytest.mark.asyncio
@patch("src.core.services.email_classification_agent.ChatOpenAI")
@patch("src.core.services.email_classification_agent.ChatGoogleGenerativeAI")
async def test_classification_agent_gemini_fails_groq_fallback(
    mock_chat_gemini: MagicMock,
    mock_chat_openai: MagicMock,
) -> None:
    """Verifies agent falls back to Groq when OpenRouter and Gemini fail."""
    fake_runnable_or = make_fake_runnable(raise_err=True)
    mock_llm_or = MagicMock()
    mock_llm_or.with_structured_output.return_value = fake_runnable_or

    fake_runnable_gem = make_fake_runnable(raise_err=True)
    mock_llm_gem = MagicMock()
    mock_llm_gem.with_structured_output.return_value = fake_runnable_gem
    mock_chat_gemini.return_value = mock_llm_gem

    fake_runnable_groq = make_fake_runnable(
        response=EmailIntakeResponseSchema(
            document_type="OTHER",
            confidence=90.0,
            reasoning=["general inquiry via groq"],
        )
    )
    mock_llm_groq = MagicMock()
    mock_llm_groq.with_structured_output.return_value = fake_runnable_groq

    def chat_openai_side_effect(**kwargs: Any) -> MagicMock:
        if kwargs.get("openai_api_base") == "https://api.groq.com/openai/v1":
            return mock_llm_groq
        return mock_llm_or

    mock_chat_openai.side_effect = chat_openai_side_effect

    with patch(
        "src.core.services.email_classification_agent.settings"
    ) as mock_settings:
        mock_settings.OPENROUTER_API_KEY = "sk-or-v1-testkey"
        mock_settings.GEMINI_API_KEY = "gemini-key"
        mock_settings.GEMINI_MODEL_NAME = "gemini-2.5-flash"
        mock_settings.GROQ_API_KEY = "groq-key"
        mock_settings.GROQ_MODEL_NAME = "llama-3.3-70b-versatile"

        agent = EmailIntakeClassificationAgent()
        res = await agent.classify("test content")

        assert res.document_type == "OTHER"
        assert res.confidence == 90.0
        assert mock_chat_openai.call_count == 4
        mock_chat_gemini.assert_called_once()
        mock_chat_openai.assert_any_call(
            openai_api_base="https://api.groq.com/openai/v1",
            openai_api_key="groq-key",
            model="llama-3.3-70b-versatile",
            max_tokens=800,
            temperature=0.0,
        )


# --- 3. Routing Service Tests ---
@pytest.mark.asyncio
async def test_routing_payment_high_confidence() -> None:
    """Verifies PAYMENT email with high confidence is auto-routed to payment ingestion."""
    mock_payment_service = AsyncMock()
    mock_dispute_client = AsyncMock()
    mock_audit_service = AsyncMock()

    mock_upload = MagicMock()
    mock_upload.id = UUID("00000000-0000-0000-0000-000000000011")
    mock_payment_service.create_upload.return_value = mock_upload

    intake = EmailIntake(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        message_id="msg123",
        customer_email="sender@company.com",
        classification="PAYMENT",
        confidence=95.0,
        raw_content="Remittance confirmation",
    )

    router = RoutingService(
        payment_upload_service=mock_payment_service,
        dispute_service_client=mock_dispute_client,
        audit_service=mock_audit_service,
    )

    await router.route_email(intake)

    assert intake.routing_status == "AUTO_ROUTED"
    assert intake.payment_upload_id == mock_upload.id
    mock_payment_service.create_upload.assert_called_once_with(
        raw_text=intake.raw_content,
        file_name="EMAIL_msg123",
        uploaded_by=SYSTEM_USER_ID,
    )
    mock_dispute_client.create_case.assert_not_called()


@pytest.mark.asyncio
async def test_routing_dispute_low_confidence_routed() -> None:
    """Verifies DISPUTE with confidence 80-89 is routed with a low-confidence audit entry."""
    mock_payment_service = AsyncMock()
    mock_dispute_client = AsyncMock()
    mock_audit_service = AsyncMock()

    mock_dispute_client.create_case.return_value = {
        "case_id": "00000000-0000-0000-0000-000000000022",
        "status": "QUEUED",
    }

    intake = EmailIntake(
        id=UUID("00000000-0000-0000-0000-000000000002"),
        message_id="msg456",
        customer_email="sender@company.com",
        classification="DISPUTE",
        confidence=85.0,
        raw_content="Wrong price invoiced",
    )

    router = RoutingService(
        payment_upload_service=mock_payment_service,
        dispute_service_client=mock_dispute_client,
        audit_service=mock_audit_service,
    )

    await router.route_email(intake)

    assert intake.routing_status == "LOW_CONFIDENCE_ROUTED"
    assert intake.dispute_case_id == UUID("00000000-0000-0000-0000-000000000022")
    mock_dispute_client.create_case.assert_called_once()
    mock_audit_service.log_event.assert_any_call(
        action="DISPUTE_LOW_CONFIDENCE",
        entity_type="EmailIntake",
        entity_id=intake.id,
        user_id=SYSTEM_USER_ID,
        metadata={"confidence": 85.0},
    )


@pytest.mark.asyncio
async def test_routing_low_confidence_threshold_manual_review() -> None:
    """Verifies any email with confidence < 80 is routed directly to the Manual Review Queue."""
    mock_payment_service = AsyncMock()
    mock_dispute_client = AsyncMock()
    mock_audit_service = AsyncMock()

    intake = EmailIntake(
        id=UUID("00000000-0000-0000-0000-000000000003"),
        message_id="msg789",
        customer_email="sender@company.com",
        classification="DISPUTE",
        confidence=75.0,
        raw_content="Confusing pricing mismatch",
    )

    router = RoutingService(
        payment_upload_service=mock_payment_service,
        dispute_service_client=mock_dispute_client,
        audit_service=mock_audit_service,
    )

    await router.route_email(intake)

    assert intake.routing_status == "MANUAL_REVIEW"
    mock_payment_service.create_upload.assert_not_called()
    mock_dispute_client.create_case.assert_not_called()
    mock_audit_service.log_event.assert_called_once_with(
        action="EMAIL_LOW_CONFIDENCE",
        entity_type="EmailIntake",
        entity_id=intake.id,
        user_id=SYSTEM_USER_ID,
        metadata={
            "classification": "DISPUTE",
            "confidence": 75.0,
            "reason": "CONFIDENCE_BELOW_THRESHOLD",
        },
    )


@pytest.mark.asyncio
async def test_route_email_manual_payment_bypasses_confidence_gate() -> None:
    """Verifies manual PAYMENT routing bypasses the confidence threshold and uses associate ID."""
    associate_id = UUID("00000000-0000-0000-0000-0000000000aa")
    mock_payment_service = AsyncMock()
    mock_dispute_client = AsyncMock()
    mock_audit_service = AsyncMock()

    mock_upload = MagicMock()
    mock_upload.id = UUID("00000000-0000-0000-0000-0000000000bb")
    mock_payment_service.create_upload.return_value = mock_upload

    intake = EmailIntake(
        id=UUID("00000000-0000-0000-0000-000000000004"),
        message_id="msg_manual_pay",
        customer_email="sender@company.com",
        classification="OTHER",
        confidence=55.0,
        raw_content="Ambiguous remittance",
        routing_status="MANUAL_REVIEW",
    )

    router = RoutingService(
        payment_upload_service=mock_payment_service,
        dispute_service_client=mock_dispute_client,
        audit_service=mock_audit_service,
    )

    await router.route_email_manual(
        intake, "PAYMENT", attachments=None, user_id=associate_id
    )

    assert intake.routing_status == "MANUAL_ROUTED"
    assert intake.payment_upload_id == mock_upload.id
    mock_payment_service.create_upload.assert_called_once_with(
        raw_text=intake.raw_content,
        file_name="EMAIL_msg_manual_pay",
        uploaded_by=associate_id,
    )
    mock_dispute_client.create_case.assert_not_called()


@pytest.mark.asyncio
async def test_route_email_manual_dispute_sets_case_id() -> None:
    """Verifies manual DISPUTE routing creates a dispute case and sets MANUAL_ROUTED."""
    associate_id = UUID("00000000-0000-0000-0000-0000000000cc")
    mock_payment_service = AsyncMock()
    mock_dispute_client = AsyncMock()
    mock_audit_service = AsyncMock()

    mock_dispute_client.create_case.return_value = {
        "case_id": "00000000-0000-0000-0000-0000000000dd",
        "status": "QUEUED",
    }

    intake = EmailIntake(
        id=UUID("00000000-0000-0000-0000-000000000005"),
        message_id="msg_manual_dispute",
        customer_email="sender@company.com",
        classification="OTHER",
        confidence=60.0,
        raw_content="Unclear pricing issue",
        routing_status="MANUAL_REVIEW",
    )

    router = RoutingService(
        payment_upload_service=mock_payment_service,
        dispute_service_client=mock_dispute_client,
        audit_service=mock_audit_service,
    )

    await router.route_email_manual(
        intake, "DISPUTE", attachments=[], user_id=associate_id
    )

    assert intake.routing_status == "MANUAL_ROUTED"
    assert intake.dispute_case_id == UUID("00000000-0000-0000-0000-0000000000dd")
    mock_dispute_client.create_case.assert_called_once()
    mock_payment_service.create_upload.assert_not_called()


# --- 4. Dispute Service Client Auth & Middlewares ---
def test_dispute_client_system_token_generation() -> None:
    """Verifies client constructs a valid system token signed with the shared key."""
    client = DisputeServiceClient()
    with patch(
        "src.handlers.http_clients.dispute_service.dispute_service_client.settings"
    ) as mock_settings:
        mock_settings.SECRET_KEY = "sharedsecret"
        mock_settings.ALGORITHM = "HS256"

        headers = client._get_headers()
        auth_header = headers["Authorization"]
        assert auth_header.startswith("Bearer ")

        token = auth_header[7:]
        decoded = jwt.decode(token, "sharedsecret", algorithms=["HS256"])
        assert decoded["sub"] == "ar-service"
        assert decoded["role"] == "SYSTEM"
        assert decoded["service"] is True


@pytest.mark.asyncio
async def test_dispute_auth_middleware_recognizes_system_token() -> None:
    """Verifies dispute-service auth middleware intercepts system token locally."""
    # Build system token
    payload = {
        "sub": "ar-service",
        "role": "SYSTEM",
        "service": True,
    }
    tok = jwt.encode(payload, "sharedsecret", algorithm="HS256")

    # Mock Request
    request = MagicMock()
    request.url.path = "/api/v1/cases/intake"
    request.method = "POST"
    request.cookies = {}
    request.headers = {"authorization": f"Bearer {tok}"}
    request.state = MagicMock()

    call_next = AsyncMock()

    # Dynamically import the dispute service middleware to avoid name collision with ar-service's src folder
    dispute_path = pathlib.Path(__file__).parent.parent.parent / "dispute-service"
    original_path = list(sys.path)
    original_modules = {}

    # Store and remove all src modules from sys.modules
    for name in list(sys.modules.keys()):
        if name == "src" or name.startswith("src."):
            original_modules[name] = sys.modules[name]
            del sys.modules[name]

    # Filter out ar-service root and src paths from sys.path to force loading from dispute-service
    def normalize_path(p: str) -> str:
        try:
            return str(pathlib.Path(p).resolve()).lower()
        except Exception:
            return str(p).lower()

    ar_root_norm = normalize_path(pathlib.Path(__file__).parent.parent)
    ar_src_norm = normalize_path(pathlib.Path(__file__).parent.parent / "src")

    temp_path = []
    for p in original_path:
        p_norm = normalize_path(p)
        if p_norm in (ar_root_norm, ar_src_norm):
            continue
        temp_path.append(p)
    temp_path.insert(0, str(dispute_path))
    sys.path = temp_path

    try:
        import src.api.middleware.auth as dispute_auth_mod

        auth_middleware = dispute_auth_mod.auth_middleware

        # Dynamic settings mock for dispute auth middleware
        from src.core.config.settings import settings as mock_disp_settings

        with (
            patch.object(mock_disp_settings, "SECRET_KEY", "sharedsecret"),
            patch.object(mock_disp_settings, "ALGORITHM", "HS256"),
        ):
            await auth_middleware(request, call_next)

            # Check that request state contains mapped user info satisfying contracts
            assert request.state.user is not None
            assert request.state.user["role"] == "ADMIN"
            assert request.state.user["email"] == "system@ar-service.internal"
            call_next.assert_called_once_with(request)
    finally:
        sys.path = original_path
        # Clean up any loaded dispute-service src modules from sys.modules
        for name in list(sys.modules.keys()):
            if name == "src" or name.startswith("src."):
                del sys.modules[name]
        # Restore original ar-service modules
        for name, mod in original_modules.items():
            sys.modules[name] = mod


# --- 5. Email Intake Service (Process Emails & Retries) ---
@pytest.mark.asyncio
@patch("src.core.services.email_intake_service.AsyncSessionLocal")
async def test_process_unread_emails_idempotency(mock_session_local: MagicMock) -> None:
    """Verifies that an email that is already processed is immediately skipped (idempotency)."""
    mock_gmail = MagicMock()
    mock_gmail.users().messages().list().execute.return_value = {
        "messages": [{"id": "msg_dup"}]
    }
    mock_gmail.users().messages().batchModify.return_value.execute.return_value = {}

    mock_db = AsyncMock()
    mock_session_local.return_value.__aenter__.return_value = mock_db

    # Mock DB return to indicate duplicate exists
    existing_intake = EmailIntake(
        id=UUID("00000000-0000-0000-0000-000000000099"),
        message_id="msg_dup",
        customer_email="customer@company.com",
        routing_status="AUTO_ROUTED",
    )

    mock_agent = MagicMock()
    mock_routing = MagicMock()
    service = EmailIntakeService(
        classification_agent=mock_agent, routing_service=mock_routing
    )

    with (
        patch.object(service, "_get_gmail_service", return_value=mock_gmail),
        patch(
            "src.data.repositories.email_intake_repository.EmailIntakeRepository.get_by_message_id",
            new_callable=AsyncMock,
        ) as mock_get_by_msg,
        patch(
            "src.core.services.audit_service.AuditService.log_event",
            new_callable=AsyncMock,
        ) as mock_log_event,
    ):
        mock_get_by_msg.return_value = existing_intake
        await service.process_unread_emails()

        # Check duplicate lookup occurred
        mock_get_by_msg.assert_called_once_with("msg_dup")

        # Verify EMAIL_DUPLICATE event logged
        mock_log_event.assert_called_once_with(
            action="EMAIL_DUPLICATE",
            entity_type="EmailIntake",
            entity_id=existing_intake.id,
            user_id=ANY,
            metadata={"message_id": "msg_dup"},
        )

        # Verify Gmail marked read
        mock_gmail.users().messages().batchModify.assert_called_once()
        mock_agent.classify.assert_not_called()
        mock_routing.route_email.assert_not_called()


@pytest.mark.asyncio
@patch("src.core.services.email_intake_service.AsyncSessionLocal")
async def test_process_unread_emails_dispute_fail_queues_retry(
    mock_session_local: MagicMock,
) -> None:
    """Verifies that when Dispute Service call fails, intake state is updated and Celery retry is queued."""
    mock_gmail = MagicMock()
    mock_gmail.users().messages().list().execute.return_value = {
        "messages": [{"id": "msg_dispute_fail"}]
    }

    email_body = "The discount was not applied."
    body_data = base64.urlsafe_b64encode(email_body.encode("UTF-8")).decode("UTF-8")
    mock_gmail.users().messages().get().execute.return_value = {
        "id": "msg_dispute_fail",
        "payload": {
            "mimeType": "text/plain",
            "headers": [{"name": "Subject", "value": "Dispute on invoice"}],
            "body": {"data": body_data},
        },
    }

    mock_db = AsyncMock()
    mock_session_local.return_value.__aenter__.return_value = mock_db

    intake = EmailIntake(
        id=UUID("00000000-0000-0000-0000-000000000088"),
        message_id="msg_dispute_fail",
        customer_email="cust@comp.com",
        classification="DISPUTE",
        confidence=92.0,
    )

    mock_agent = AsyncMock()
    mock_agent.classify.return_value = EmailIntakeResponseSchema(
        document_type="DISPUTE",
        confidence=92.0,
        reasoning=["dispute keywords"],
    )

    # Route email raises exception due to Dispute Service HTTP error
    mock_routing = MagicMock()
    mock_routing.route_email = AsyncMock(
        side_effect=RuntimeError("Dispute Service Offline")
    )

    service = EmailIntakeService(
        classification_agent=mock_agent, routing_service=mock_routing
    )

    with (
        patch.object(service, "_get_gmail_service", return_value=mock_gmail),
        patch(
            "src.data.repositories.email_intake_repository.EmailIntakeRepository.get_by_message_id",
            new_callable=AsyncMock,
            return_value=None,
        ),
        patch(
            "src.data.repositories.email_intake_repository.EmailIntakeRepository.create_intake",
            new_callable=AsyncMock,
            return_value=intake,
        ),
        patch(
            "src.data.repositories.email_intake_repository.EmailIntakeRepository.get_by_id",
            new_callable=AsyncMock,
            return_value=intake,
        ),
        patch(
            "src.data.repositories.email_intake_repository.EmailIntakeRepository.update_intake",
            new_callable=AsyncMock,
        ) as mock_update,
        patch(
            "src.core.services.audit_service.AuditService.log_event",
            new_callable=AsyncMock,
        ),
        patch(
            "src.background.tasks.email_tasks.retry_dispute_case_creation_task.delay"
        ) as mock_celery_delay,
    ):
        await service.process_unread_emails()

        # Database session should rollback the failed transaction
        mock_db.rollback.assert_called_once()

        # Check status was set to FAILED and error stored in database
        assert intake.routing_status == "FAILED"
        assert "Routing error: Dispute Service Offline" in intake.error_message
        mock_update.assert_called_once()

        # Celery retry task was successfully scheduled
        mock_celery_delay.assert_called_once_with(str(intake.id))

        # Gmail message remains UNREAD (batchModify not called)
        mock_gmail.users().messages().batchModify.assert_not_called()


# --- 6. Manual Review Confirm Actions ---
def _make_manual_review_intake(**overrides) -> EmailIntake:
    """Builds a MANUAL_REVIEW intake with sensible defaults for confirm tests."""
    defaults = {
        "id": UUID("00000000-0000-0000-0000-0000000000e1"),
        "message_id": "msg_manual_review",
        "customer_email": "sender@company.com",
        "classification": "OTHER",
        "confidence": 65.0,
        "raw_content": "Needs human review",
        "routing_status": "MANUAL_REVIEW",
    }
    defaults.update(overrides)
    return EmailIntake(**defaults)


@pytest.mark.asyncio
async def test_confirm_manual_action_route_payment() -> None:
    """Verifies ROUTE_PAYMENT sets payment_upload_id and MANUAL_ROUTED."""
    associate_id = UUID("00000000-0000-0000-0000-0000000000f1")
    intake = _make_manual_review_intake()

    mock_repo = AsyncMock()
    mock_repo.get_by_id.return_value = intake
    mock_repo.refresh_intake = AsyncMock(side_effect=lambda item: item)

    mock_routing = MagicMock()
    mock_routing.route_email_manual = AsyncMock()
    mock_routing.audit_service = AsyncMock()

    service = EmailIntakeService(
        classification_agent=MagicMock(),
        routing_service=mock_routing,
        intake_repository=mock_repo,
    )

    result = await service.confirm_manual_action(
        intake.id,
        EmailIntakeManualActionRequest(action="ROUTE_PAYMENT"),
        user_id=associate_id,
    )

    assert result is intake
    assert intake.classification == "PAYMENT"
    mock_routing.route_email_manual.assert_called_once_with(
        intake,
        "PAYMENT",
        attachments=None,
        user_id=associate_id,
    )
    mock_repo.update_intake.assert_called_once_with(intake)
    mock_repo.refresh_intake.assert_called_once_with(intake)
    mock_repo.commit.assert_not_called()


@pytest.mark.asyncio
async def test_confirm_manual_action_route_dispute_fetches_attachments() -> None:
    """Verifies ROUTE_DISPUTE re-fetches Gmail PDFs before manual routing."""
    associate_id = UUID("00000000-0000-0000-0000-0000000000f2")
    intake = _make_manual_review_intake(message_id="msg_dispute_fetch")
    pdf_dtos = [
        MagicMock(filename="invoice.pdf", mime_type="application/pdf"),
    ]

    mock_repo = AsyncMock()
    mock_repo.get_by_id.return_value = intake
    mock_repo.refresh_intake = AsyncMock(side_effect=lambda item: item)

    mock_routing = MagicMock()
    mock_routing.route_email_manual = AsyncMock()
    mock_routing.audit_service = AsyncMock()

    service = EmailIntakeService(
        classification_agent=MagicMock(),
        routing_service=mock_routing,
        intake_repository=mock_repo,
    )

    with patch.object(
        service, "_fetch_pdf_attachments", return_value=pdf_dtos
    ) as mock_fetch:
        await service.confirm_manual_action(
            intake.id,
            EmailIntakeManualActionRequest(action="ROUTE_DISPUTE"),
            user_id=associate_id,
        )

    mock_fetch.assert_called_once_with("msg_dispute_fetch")
    assert intake.classification == "DISPUTE"
    mock_routing.route_email_manual.assert_called_once_with(
        intake,
        "DISPUTE",
        attachments=pdf_dtos,
        user_id=associate_id,
    )
    mock_repo.refresh_intake.assert_called_once_with(intake)
    mock_repo.commit.assert_not_called()


@pytest.mark.asyncio
async def test_confirm_manual_action_dismiss() -> None:
    """Verifies DISMISS sets DISMISSED and logs audit without downstream routing."""
    associate_id = UUID("00000000-0000-0000-0000-0000000000f3")
    intake = _make_manual_review_intake()

    mock_repo = AsyncMock()
    mock_repo.get_by_id.return_value = intake
    mock_repo.refresh_intake = AsyncMock(side_effect=lambda item: item)

    mock_routing = MagicMock()
    mock_routing.route_email_manual = AsyncMock()
    mock_routing.audit_service = AsyncMock()

    service = EmailIntakeService(
        classification_agent=MagicMock(),
        routing_service=mock_routing,
        intake_repository=mock_repo,
    )

    result = await service.confirm_manual_action(
        intake.id,
        EmailIntakeManualActionRequest(action="DISMISS", reason="Not relevant"),
        user_id=associate_id,
    )

    assert result.routing_status == "DISMISSED"
    mock_routing.route_email_manual.assert_not_called()
    mock_routing.audit_service.log_event.assert_called_once_with(
        action="EMAIL_MANUALLY_DISMISSED",
        entity_type="EmailIntake",
        entity_id=intake.id,
        user_id=associate_id,
        metadata={"reason": "Not relevant"},
    )
    mock_repo.update_intake.assert_called_once_with(intake)
    mock_repo.refresh_intake.assert_called_once_with(intake)
    mock_repo.commit.assert_not_called()


@pytest.mark.asyncio
async def test_confirm_manual_action_rejects_non_actionable_status() -> None:
    """Verifies confirm returns 409 when intake is not in MANUAL_REVIEW."""
    intake = _make_manual_review_intake(routing_status="DISMISSED")

    mock_repo = AsyncMock()
    mock_repo.get_by_id.return_value = intake

    service = EmailIntakeService(
        classification_agent=MagicMock(),
        routing_service=MagicMock(),
        intake_repository=mock_repo,
    )

    with pytest.raises(BusinessException) as exc_info:
        await service.confirm_manual_action(
            intake.id,
            EmailIntakeManualActionRequest(action="DISMISS"),
            user_id=UUID("00000000-0000-0000-0000-0000000000f4"),
        )

    assert exc_info.value.status_code == 409
    mock_repo.update_intake.assert_not_called()
    mock_repo.commit.assert_not_called()


@pytest.mark.asyncio
async def test_confirm_manual_action_integration_route_payment() -> None:
    """End-to-end confirm: low-confidence MANUAL_REVIEW intake routes as PAYMENT."""
    associate_id = UUID("00000000-0000-0000-0000-0000000000f5")
    intake = _make_manual_review_intake(confidence=55.0, classification="DISPUTE")

    mock_payment_service = AsyncMock()
    mock_upload = MagicMock()
    mock_upload.id = UUID("00000000-0000-0000-0000-0000000000f6")
    mock_payment_service.create_upload.return_value = mock_upload

    mock_dispute_client = AsyncMock()
    mock_audit_service = AsyncMock()

    router = RoutingService(
        payment_upload_service=mock_payment_service,
        dispute_service_client=mock_dispute_client,
        audit_service=mock_audit_service,
    )

    mock_repo = AsyncMock()
    mock_repo.get_by_id.return_value = intake
    mock_repo.refresh_intake = AsyncMock(side_effect=lambda item: item)

    service = EmailIntakeService(
        classification_agent=MagicMock(),
        routing_service=router,
        intake_repository=mock_repo,
    )

    result = await service.confirm_manual_action(
        intake.id,
        EmailIntakeManualActionRequest(action="ROUTE_PAYMENT"),
        user_id=associate_id,
    )

    assert result.routing_status == "MANUAL_ROUTED"
    assert result.payment_upload_id == mock_upload.id
    assert result.classification == "PAYMENT"
    mock_dispute_client.create_case.assert_not_called()
