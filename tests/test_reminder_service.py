"""Unit tests for ReminderService outbound email integration."""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.core.services.gmail_send_service import GmailSendException, SendResult
from src.core.services.reminder_service import ReminderService
from src.data.models.postgres.collection_case import CollectionCase


def _build_reminder_service(gmail_send_service: AsyncMock) -> ReminderService:
    return ReminderService(
        case_repo=AsyncMock(),
        template_repo=AsyncMock(),
        history_repo=AsyncMock(),
        activity_service=AsyncMock(),
        audit_service=AsyncMock(),
        gmail_send_service=gmail_send_service,
    )


@pytest.mark.asyncio
async def test_generate_reminder_marks_sent_on_success():
    gmail_send = AsyncMock()
    gmail_send.send_email.return_value = SendResult(
        gmail_message_id="msg-1",
        gmail_thread_id="thread-1",
        rfc_message_id="<msg-1@gmail.com>",
        sent=True,
    )

    service = _build_reminder_service(gmail_send)
    case_id = uuid4()
    template_id = uuid4()

    mock_case = MagicMock(spec=CollectionCase)
    mock_case.id = case_id
    mock_case.status = "IN_PROGRESS"
    mock_case.aging_bucket = "0-30"
    mock_case.invoice.status = "PENDING"
    mock_case.invoice.outstanding_amount = 1000.0
    mock_case.customer.email = "customer@example.com"

    mock_template = MagicMock()
    mock_template.id = template_id
    mock_template.subject = "Payment reminder"
    mock_template.body = "Please pay."

    service.case_repo.get_by_id.return_value = mock_case
    service.template_repo.get_by_bucket.return_value = mock_template
    service.history_repo.get_most_recent_for_case.return_value = None
    service.history_repo.get_reminder_count.return_value = 0

    mock_reminder = MagicMock()
    service.history_repo.create_reminder.return_value = mock_reminder

    now = datetime.now()
    result = await service.generate_reminder(case_id, now)

    assert result is mock_reminder
    assert mock_reminder.status == "SENT"
    assert mock_reminder.sent_at == now
    assert mock_reminder.gmail_message_id == "msg-1"
    service.activity_service.create_activity.assert_called_once()
    service.audit_service.log_event.assert_called_once()


@pytest.mark.asyncio
async def test_generate_reminder_stays_pending_when_send_disabled():
    gmail_send = AsyncMock()
    gmail_send.send_email.return_value = SendResult(
        gmail_message_id=None,
        gmail_thread_id=None,
        rfc_message_id=None,
        sent=False,
    )

    service = _build_reminder_service(gmail_send)
    case_id = uuid4()

    mock_case = MagicMock(spec=CollectionCase)
    mock_case.id = case_id
    mock_case.status = "IN_PROGRESS"
    mock_case.aging_bucket = "0-30"
    mock_case.invoice.status = "PENDING"
    mock_case.invoice.outstanding_amount = 1000.0
    mock_case.customer.email = "customer@example.com"

    mock_template = MagicMock()
    mock_template.id = uuid4()
    mock_template.subject = "Payment reminder"
    mock_template.body = "Please pay."

    service.case_repo.get_by_id.return_value = mock_case
    service.template_repo.get_by_bucket.return_value = mock_template
    service.history_repo.get_most_recent_for_case.return_value = None
    service.history_repo.get_reminder_count.return_value = 0

    mock_reminder = MagicMock()
    mock_reminder.status = "PENDING"
    mock_reminder.sent_at = None
    service.history_repo.create_reminder.return_value = mock_reminder

    result = await service.generate_reminder(case_id, datetime.now())

    assert result is mock_reminder
    assert mock_reminder.status == "PENDING"
    service.activity_service.create_activity.assert_not_called()


@pytest.mark.asyncio
async def test_generate_reminder_marks_failed_on_gmail_error():
    gmail_send = AsyncMock()
    gmail_send.send_email.side_effect = GmailSendException("Gmail send failed")

    service = _build_reminder_service(gmail_send)
    case_id = uuid4()

    mock_case = MagicMock(spec=CollectionCase)
    mock_case.id = case_id
    mock_case.status = "IN_PROGRESS"
    mock_case.aging_bucket = "0-30"
    mock_case.invoice.status = "PENDING"
    mock_case.invoice.outstanding_amount = 1000.0
    mock_case.customer.email = "customer@example.com"

    mock_template = MagicMock()
    mock_template.id = uuid4()
    mock_template.subject = "Payment reminder"
    mock_template.body = "Please pay."

    service.case_repo.get_by_id.return_value = mock_case
    service.template_repo.get_by_bucket.return_value = mock_template
    service.history_repo.get_most_recent_for_case.return_value = None
    service.history_repo.get_reminder_count.return_value = 0

    mock_reminder = MagicMock()
    mock_reminder.status = "PENDING"
    service.history_repo.create_reminder.return_value = mock_reminder

    result = await service.generate_reminder(case_id, datetime.now())

    assert result is mock_reminder
    assert mock_reminder.status == "FAILED"
    service.activity_service.create_activity.assert_not_called()
