from datetime import date, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.core.exceptions.business_exceptions import (
    CollectionCaseNotFoundException,
    PromiseValidationException,
)
from src.core.services.aging_calculation_service import AgingCalculationService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.escalation_service import EscalationService
from src.core.services.payment_promise_service import PaymentPromiseService
from src.data.models.postgres.collection_case import CollectionCase


def test_aging_calculation():
    """Verify aging bucket assignments relative to today's date."""
    today = date(2026, 6, 20)

    # Future due date -> CURRENT
    assert (
        AgingCalculationService.calculate_bucket(date(2026, 6, 21), today) == "CURRENT"
    )

    # Overdue 10 days -> 0-30
    assert AgingCalculationService.calculate_bucket(date(2026, 6, 10), today) == "0-30"

    # Overdue 45 days -> 31-60
    assert AgingCalculationService.calculate_bucket(date(2026, 5, 6), today) == "31-60"

    # Overdue 75 days -> 61-90
    assert AgingCalculationService.calculate_bucket(date(2026, 4, 6), today) == "61-90"

    # Overdue 100 days -> 90_PLUS
    assert (
        AgingCalculationService.calculate_bucket(date(2026, 3, 6), today) == "90_PLUS"
    )


def test_priority_rules():
    """Verify priority mapping for aging buckets."""
    assert AgingCalculationService.calculate_priority("90_PLUS") == "HIGH"
    assert AgingCalculationService.calculate_priority("61-90") == "HIGH"
    assert AgingCalculationService.calculate_priority("31-60") == "MEDIUM"
    assert AgingCalculationService.calculate_priority("0-30") == "LOW"
    assert AgingCalculationService.calculate_priority("CURRENT") == "LOW"


@pytest.mark.asyncio
async def test_activity_service_idempotency():
    """Verify activity service avoids logging duplicate activities."""
    repo = AsyncMock()
    repo.check_identical_exists.return_value = True

    service = CollectionActivityService(repo)
    result = await service.create_activity(
        collection_case_id=uuid4(),
        activity_type="ESCALATED",
        notes="Testing idempotency",
    )

    assert result is None
    repo.create_activity.assert_not_called()


@pytest.mark.asyncio
async def test_promise_service_validation():
    """Verify validation exceptions are raised for invalid payment promises."""
    promise_repo = AsyncMock()
    case_repo = AsyncMock()
    activity_service = AsyncMock()
    audit_service = AsyncMock()

    service = PaymentPromiseService(
        promise_repo, case_repo, activity_service, audit_service
    )

    # 1. Promised amount <= 0
    with pytest.raises(PromiseValidationException, match="greater than zero"):
        await service.create_promise(
            collection_case_id=uuid4(),
            promised_amount=0.0,
            promised_date=date(2026, 7, 1),
            today=date(2026, 6, 20),
        )

    # 2. Case not found
    case_repo.get_by_id.return_value = None
    with pytest.raises(CollectionCaseNotFoundException):
        await service.create_promise(
            collection_case_id=uuid4(),
            promised_amount=100.0,
            promised_date=date(2026, 7, 1),
            today=date(2026, 6, 20),
        )

    # 3. Promised amount > outstanding amount
    mock_case = MagicMock(spec=CollectionCase)
    mock_case.invoice.outstanding_amount = 500.0
    case_repo.get_by_id.return_value = mock_case

    with pytest.raises(
        PromiseValidationException, match="cannot exceed invoice outstanding amount"
    ):
        await service.create_promise(
            collection_case_id=uuid4(),
            promised_amount=600.0,
            promised_date=date(2026, 7, 1),
            today=date(2026, 6, 20),
        )

    # 4. Promised date in the past
    with pytest.raises(PromiseValidationException, match="cannot be in the past"):
        await service.create_promise(
            collection_case_id=uuid4(),
            promised_amount=300.0,
            promised_date=date(2026, 6, 19),
            today=date(2026, 6, 20),
        )


@pytest.mark.asyncio
async def test_escalation_service_idempotency():
    """Verify escalation service skips already escalated cases."""
    case_repo = AsyncMock()
    user_repo = AsyncMock()
    activity_service = AsyncMock()
    audit_service = AsyncMock()

    mock_case = MagicMock(spec=CollectionCase)
    mock_case.status = "ESCALATED"
    case_repo.get_by_id.return_value = mock_case

    service = EscalationService(case_repo, user_repo, activity_service, audit_service)
    result = await service.escalate_case(uuid4(), datetime.now())

    assert result == mock_case
    case_repo.update_collection_case.assert_not_called()
