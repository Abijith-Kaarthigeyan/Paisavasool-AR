"""Unit tests for PoLinkService.try_link_invoice."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.core.services.po_link_service import PoLinkService


@pytest.mark.asyncio
async def test_try_link_invoice_skips_without_po_number():
    po_repo = MagicMock()
    service = PoLinkService(po_repo)
    invoice = SimpleNamespace(po_number=None, po_id=None, invoice_number="INV-1")

    result = await service.try_link_invoice(invoice)

    assert result is invoice
    po_repo.find_by_customer_and_po_number.assert_not_called()


@pytest.mark.asyncio
async def test_try_link_invoice_skips_when_already_linked():
    po_repo = MagicMock()
    service = PoLinkService(po_repo)
    invoice = SimpleNamespace(
        po_number="PO-1",
        po_id=uuid4(),
        invoice_number="INV-1",
    )

    result = await service.try_link_invoice(invoice)

    assert result is invoice
    po_repo.find_by_customer_and_po_number.assert_not_called()


@pytest.mark.asyncio
async def test_try_link_invoice_links_single_match():
    po_id = uuid4()
    customer_id = uuid4()
    po_repo = MagicMock()
    po_repo.find_by_customer_and_po_number = AsyncMock(
        return_value=[SimpleNamespace(id=po_id)]
    )
    po_repo.find_by_po_number = AsyncMock(return_value=[])
    po_repo.db = MagicMock()
    po_repo.db.flush = AsyncMock()
    po_repo.get_by_id = AsyncMock(
        return_value=SimpleNamespace(id=po_id, status="OPEN", total_amount=1000.0)
    )
    po_repo.count_linked_invoices = AsyncMock(return_value=1)
    po_repo.sum_linked_invoice_totals = AsyncMock(return_value=400.0)
    po_repo.update_status = AsyncMock(
        return_value=SimpleNamespace(id=po_id, status="PARTIALLY_INVOICED")
    )
    service = PoLinkService(po_repo)
    invoice = SimpleNamespace(
        po_number="PO-1",
        po_id=None,
        invoice_number="INV-1",
        customer_id=customer_id,
    )

    result = await service.try_link_invoice(invoice)

    assert result.po_id == po_id
    po_repo.db.flush.assert_awaited_once()
    po_repo.update_status.assert_awaited_once_with(
        po_repo.get_by_id.return_value, "PARTIALLY_INVOICED"
    )
    po_repo.find_by_po_number.assert_not_called()


@pytest.mark.asyncio
async def test_try_link_invoice_sets_fully_invoiced_when_covered():
    po_id = uuid4()
    customer_id = uuid4()
    po_repo = MagicMock()
    po_repo.find_by_customer_and_po_number = AsyncMock(
        return_value=[SimpleNamespace(id=po_id)]
    )
    po_repo.find_by_po_number = AsyncMock(return_value=[])
    po_repo.db = MagicMock()
    po_repo.db.flush = AsyncMock()
    po_repo.get_by_id = AsyncMock(
        return_value=SimpleNamespace(id=po_id, status="OPEN", total_amount=1000.0)
    )
    po_repo.count_linked_invoices = AsyncMock(return_value=1)
    po_repo.sum_linked_invoice_totals = AsyncMock(return_value=1000.0)
    po_repo.update_status = AsyncMock(
        return_value=SimpleNamespace(id=po_id, status="FULLY_INVOICED")
    )
    service = PoLinkService(po_repo)
    invoice = SimpleNamespace(
        po_number="PO-1",
        po_id=None,
        invoice_number="INV-1",
        customer_id=customer_id,
    )

    result = await service.try_link_invoice(invoice)

    assert result.po_id == po_id
    po_repo.update_status.assert_awaited_once_with(
        po_repo.get_by_id.return_value, "FULLY_INVOICED"
    )


@pytest.mark.asyncio
async def test_try_link_invoice_falls_back_to_unique_po_number():
    po_id = uuid4()
    invoice_customer = uuid4()
    po_customer = uuid4()
    po_repo = MagicMock()
    po_repo.find_by_customer_and_po_number = AsyncMock(return_value=[])
    po_repo.find_by_po_number = AsyncMock(
        return_value=[SimpleNamespace(id=po_id, customer_id=po_customer)]
    )
    po_repo.db = MagicMock()
    po_repo.db.flush = AsyncMock()
    po_repo.get_by_id = AsyncMock(
        return_value=SimpleNamespace(id=po_id, status="OPEN", total_amount=1000.0)
    )
    po_repo.count_linked_invoices = AsyncMock(return_value=1)
    po_repo.sum_linked_invoice_totals = AsyncMock(return_value=400.0)
    po_repo.update_status = AsyncMock(
        return_value=SimpleNamespace(id=po_id, status="PARTIALLY_INVOICED")
    )
    service = PoLinkService(po_repo)
    invoice = SimpleNamespace(
        po_number="PO-GL-1",
        po_id=None,
        invoice_number="INV-1",
        customer_id=invoice_customer,
    )

    result = await service.try_link_invoice(invoice)

    assert result.po_id == po_id
    po_repo.find_by_po_number.assert_awaited_once_with("PO-GL-1")


@pytest.mark.asyncio
async def test_try_link_invoice_skips_ambiguous_matches():
    customer_id = uuid4()
    po_repo = MagicMock()
    po_repo.find_by_customer_and_po_number = AsyncMock(
        return_value=[SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())]
    )
    po_repo.find_by_po_number = AsyncMock(return_value=[])
    service = PoLinkService(po_repo)
    invoice = SimpleNamespace(
        po_number="PO-DUP",
        po_id=None,
        invoice_number="INV-1",
        customer_id=customer_id,
    )

    result = await service.try_link_invoice(invoice)

    assert result.po_id is None
    po_repo.find_by_po_number.assert_not_called()


@pytest.mark.asyncio
async def test_link_invoices_for_po_links_unlinked_invoices():
    po_id = uuid4()
    customer_id = uuid4()
    po_repo = MagicMock()
    po_repo.db = MagicMock()
    po_repo.db.flush = AsyncMock()
    po_repo.get_by_id = AsyncMock(
        return_value=SimpleNamespace(id=po_id, status="OPEN", total_amount=1000.0)
    )
    po_repo.count_linked_invoices = AsyncMock(return_value=2)
    po_repo.sum_linked_invoice_totals = AsyncMock(return_value=1000.0)
    po_repo.update_status = AsyncMock(
        return_value=SimpleNamespace(id=po_id, status="FULLY_INVOICED")
    )
    invoice_repo = MagicMock()
    inv1 = SimpleNamespace(po_id=None)
    inv2 = SimpleNamespace(po_id=None)
    invoice_repo.find_unlinked_by_customer_and_po_number = AsyncMock(
        return_value=[inv1, inv2]
    )
    invoice_repo.find_unlinked_by_po_number = AsyncMock(return_value=[])
    service = PoLinkService(po_repo, invoice_repository=invoice_repo)
    purchase_order = SimpleNamespace(
        id=po_id,
        customer_id=customer_id,
        po_number="PO-100",
    )

    linked = await service.link_invoices_for_po(purchase_order)

    assert linked == 2
    assert inv1.po_id == po_id
    assert inv2.po_id == po_id
    po_repo.db.flush.assert_awaited_once()
    po_repo.update_status.assert_awaited_once_with(
        po_repo.get_by_id.return_value, "FULLY_INVOICED"
    )
    invoice_repo.find_unlinked_by_po_number.assert_not_called()


@pytest.mark.asyncio
async def test_refresh_po_status_noop_when_already_correct():
    po_id = uuid4()
    po = SimpleNamespace(id=po_id, status="PARTIALLY_INVOICED", total_amount=1000.0)
    po_repo = MagicMock()
    po_repo.get_by_id = AsyncMock(return_value=po)
    po_repo.count_linked_invoices = AsyncMock(return_value=1)
    po_repo.sum_linked_invoice_totals = AsyncMock(return_value=400.0)
    po_repo.update_status = AsyncMock()
    service = PoLinkService(po_repo)

    result = await service._refresh_po_status(po_id)

    assert result is po
    po_repo.update_status.assert_not_called()


@pytest.mark.asyncio
async def test_link_invoices_for_po_returns_zero_when_none_found():
    po_repo = MagicMock()
    invoice_repo = MagicMock()
    invoice_repo.find_unlinked_by_customer_and_po_number = AsyncMock(return_value=[])
    invoice_repo.find_unlinked_by_po_number = AsyncMock(return_value=[])
    service = PoLinkService(po_repo, invoice_repository=invoice_repo)
    purchase_order = SimpleNamespace(
        id=uuid4(),
        customer_id=uuid4(),
        po_number="PO-200",
    )

    linked = await service.link_invoices_for_po(purchase_order)

    assert linked == 0
    invoice_repo.find_unlinked_by_po_number.assert_awaited_once_with("PO-200")
