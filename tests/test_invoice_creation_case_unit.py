"""Unit tests for immediate collection-case creation on invoice create."""

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.invoice_creation_service import InvoiceCreationService


@pytest.mark.asyncio
async def test_ensure_case_creates_when_overdue():
    case_repo = MagicMock()
    case_repo.get_active_by_invoice_id = AsyncMock(return_value=None)
    created = SimpleNamespace(id=uuid4())

    service = CollectionCaseService(
        case_repo=case_repo,
        user_repo=MagicMock(),
        activity_service=MagicMock(),
        reminder_service=MagicMock(),
        audit_service=MagicMock(),
    )
    service.create_case = AsyncMock(return_value=created)

    today = date.today()
    result = await service.ensure_case_for_overdue_invoice(
        invoice_id=uuid4(),
        customer_id=uuid4(),
        due_date=today - timedelta(days=10),
        outstanding_amount=1000.0,
        today=today,
    )

    assert result is created
    service.create_case.assert_awaited_once()
    kwargs = service.create_case.await_args.kwargs
    assert kwargs["aging_bucket"] == "0-30"
    assert kwargs["priority"] == "LOW"


@pytest.mark.asyncio
async def test_ensure_case_skips_when_current():
    case_repo = MagicMock()
    case_repo.get_active_by_invoice_id = AsyncMock()

    service = CollectionCaseService(
        case_repo=case_repo,
        user_repo=MagicMock(),
        activity_service=MagicMock(),
        reminder_service=MagicMock(),
        audit_service=MagicMock(),
    )
    service.create_case = AsyncMock()

    today = date.today()
    result = await service.ensure_case_for_overdue_invoice(
        invoice_id=uuid4(),
        customer_id=uuid4(),
        due_date=today + timedelta(days=5),
        outstanding_amount=1000.0,
        today=today,
    )

    assert result is None
    service.create_case.assert_not_awaited()
    case_repo.get_active_by_invoice_id.assert_not_awaited()


@pytest.mark.asyncio
async def test_ensure_case_returns_existing_active_case():
    existing = SimpleNamespace(id=uuid4())
    case_repo = MagicMock()
    case_repo.get_active_by_invoice_id = AsyncMock(return_value=existing)

    service = CollectionCaseService(
        case_repo=case_repo,
        user_repo=MagicMock(),
        activity_service=MagicMock(),
        reminder_service=MagicMock(),
        audit_service=MagicMock(),
    )
    service.create_case = AsyncMock()

    today = date.today()
    result = await service.ensure_case_for_overdue_invoice(
        invoice_id=uuid4(),
        customer_id=uuid4(),
        due_date=today - timedelta(days=40),
        outstanding_amount=500.0,
        today=today,
    )

    assert result is existing
    service.create_case.assert_not_awaited()


@pytest.mark.asyncio
async def test_invoice_creation_syncs_snapshot_and_case():
    invoice_id = uuid4()
    customer_id = uuid4()
    today = date.today()
    invoice = SimpleNamespace(
        id=invoice_id,
        customer_id=customer_id,
        due_date=today - timedelta(days=12),
        outstanding_amount=2500.0,
        invoice_number="INV-1",
    )

    invoice_repo = MagicMock()
    invoice_repo.create_invoice = AsyncMock(return_value=invoice)
    snapshot_repo = MagicMock()
    snapshot_repo.create_or_update_snapshot = AsyncMock()
    case_service = MagicMock()
    case_service.ensure_case_for_overdue_invoice = AsyncMock(
        return_value=SimpleNamespace(id=uuid4())
    )

    service = InvoiceCreationService(
        invoice_repository=invoice_repo,
        collection_case_service=case_service,
        aging_snapshot_repository=snapshot_repo,
    )

    result = await service.create_invoice(
        invoice_number="INV-1",
        customer_id=customer_id,
        invoice_date=today - timedelta(days=30),
        due_date=today - timedelta(days=12),
        currency="INR",
        subtotal_amount=2500.0,
        tax_amount=0.0,
        total_amount=2500.0,
        batch_id=uuid4(),
        today=today,
    )

    assert result is invoice
    snapshot_repo.create_or_update_snapshot.assert_awaited_once()
    snap_kwargs = snapshot_repo.create_or_update_snapshot.await_args.kwargs
    assert snap_kwargs["aging_bucket"] == "0-30"
    case_service.ensure_case_for_overdue_invoice.assert_awaited_once()


@pytest.mark.asyncio
async def test_invoice_creation_without_collections_deps_skips_sync():
    invoice = SimpleNamespace(id=uuid4(), invoice_number="INV-2")
    invoice_repo = MagicMock()
    invoice_repo.create_invoice = AsyncMock(return_value=invoice)

    service = InvoiceCreationService(invoice_repository=invoice_repo)
    result = await service.create_invoice(
        invoice_number="INV-2",
        customer_id=uuid4(),
        invoice_date=date.today(),
        due_date=date.today(),
        currency="INR",
        subtotal_amount=100.0,
        tax_amount=0.0,
        total_amount=100.0,
        batch_id=uuid4(),
    )

    assert result is invoice
