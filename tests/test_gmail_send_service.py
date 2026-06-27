"""Unit tests for GmailSendService."""

from unittest.mock import MagicMock, patch

import pytest

from src.core.services.gmail_send_service import GmailSendService, SendResult


@pytest.mark.asyncio
async def test_send_email_disabled_returns_noop():
    with patch(
        "src.core.services.gmail_send_service.settings.EMAIL_SEND_ENABLED", False
    ):
        service = GmailSendService()
        result = await service.send_email(
            to="customer@example.com",
            subject="Reminder",
            body="Please pay your invoice.",
        )

    assert result == SendResult(
        gmail_message_id=None,
        gmail_thread_id=None,
        rfc_message_id=None,
        sent=False,
    )


@pytest.mark.asyncio
async def test_send_email_builds_mime_and_calls_gmail_api():
    mock_service = MagicMock()
    mock_service.users.return_value.getProfile.return_value.execute.return_value = {
        "emailAddress": "collections@paisavasool.com"
    }
    mock_service.users.return_value.messages.return_value.send.return_value.execute.return_value = {
        "id": "msg-123",
        "threadId": "thread-456",
    }
    mock_service.users.return_value.messages.return_value.get.return_value.execute.return_value = {
        "payload": {
            "headers": [{"name": "Message-ID", "value": "<sent-msg@gmail.com>"}]
        }
    }

    with (
        patch("src.core.services.gmail_send_service.settings.EMAIL_SEND_ENABLED", True),
        patch(
            "src.core.services.gmail_send_service.get_gmail_service",
            return_value=mock_service,
        ),
    ):
        service = GmailSendService()
        result = await service.send_email(
            to="customer@example.com",
            subject="Payment reminder",
            body="Your invoice is overdue.",
            thread_id="thread-456",
            in_reply_to="original@gmail.com",
            references="<original@gmail.com>",
        )

    assert result.sent is True
    assert result.gmail_message_id == "msg-123"
    assert result.gmail_thread_id == "thread-456"
    assert result.rfc_message_id == "<sent-msg@gmail.com>"

    send_call = mock_service.users.return_value.messages.return_value.send
    send_call.assert_called_once()
    send_body = send_call.call_args.kwargs["body"]
    assert send_body["threadId"] == "thread-456"
    assert isinstance(send_body["raw"], str)
    assert send_body["raw"]
