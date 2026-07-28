"""API tests for POST /api/v1/emails/send."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from jose import jwt

from main import app
from src.config.settings import settings
from src.core.services.gmail_send_service import SendResult


def _service_jwt() -> str:
    payload = {
        "sub": "dispute-service",
        "email": "system@dispute-service.internal",
        "role": "ADMIN",
        "is_active": True,
        "service": True,
        "exp": datetime.now(UTC) + timedelta(hours=1),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


@pytest.mark.asyncio
async def test_email_send_api_with_service_jwt():
    mock_send = AsyncMock(
        return_value=SendResult(
            gmail_message_id="msg-api-1",
            gmail_thread_id="thread-api-1",
            rfc_message_id="<msg-api-1@gmail.com>",
            sent=True,
        )
    )

    with patch(
        "src.api.rest.routes.email_send_routes.GmailSendService.send_email",
        mock_send,
    ):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/emails/send",
                headers={"Authorization": f"Bearer {_service_jwt()}"},
                json={
                    "to": "customer@example.com",
                    "subject": "Dispute update",
                    "body": "We received your dispute.",
                    "thread_id": "thread-api-1",
                    "in_reply_to": "<original@gmail.com>",
                    "references": "<original@gmail.com>",
                },
            )

    assert response.status_code == 200
    data = response.json()
    assert data["sent"] is True
    assert data["gmail_message_id"] == "msg-api-1"
    assert data["gmail_thread_id"] == "thread-api-1"
    mock_send.assert_awaited_once()
