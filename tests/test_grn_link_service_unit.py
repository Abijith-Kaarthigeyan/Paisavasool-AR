"""Unit tests for GrnLinkService auto-link and manual link."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.core.exceptions.business_exceptions import (
    GoodsReceiptNoteNotFoundException,
    PurchaseOrderNotFoundException,
)
from src.core.services.grn_link_service import GrnLinkService


@pytest.mark.asyncio
async def test_resolve_po_links_unique_match():
    po_id = uuid4()
    po_repo = MagicMock()
    po_repo.find_by_po_number = AsyncMock(
        return_value=[SimpleNamespace(id=po_id, po_number="PO-1")]
    )
    service = GrnLinkService(MagicMock(), po_repo)

    linked_id, status = await service.resolve_po_for_number("PO-1")

    assert linked_id == po_id
    assert status == "LINKED"


@pytest.mark.asyncio
async def test_resolve_po_unlinked_when_missing():
    po_repo = MagicMock()
    po_repo.find_by_po_number = AsyncMock(return_value=[])
    service = GrnLinkService(MagicMock(), po_repo)

    linked_id, status = await service.resolve_po_for_number("PO-MISSING")

    assert linked_id is None
    assert status == "UNLINKED"


@pytest.mark.asyncio
async def test_resolve_po_unlinked_when_ambiguous():
    po_repo = MagicMock()
    po_repo.find_by_po_number = AsyncMock(
        return_value=[
            SimpleNamespace(id=uuid4(), po_number="PO-1"),
            SimpleNamespace(id=uuid4(), po_number="PO-1"),
        ]
    )
    service = GrnLinkService(MagicMock(), po_repo)

    linked_id, status = await service.resolve_po_for_number("PO-1")

    assert linked_id is None
    assert status == "UNLINKED"


@pytest.mark.asyncio
async def test_resolve_po_unlinked_without_po_number():
    po_repo = MagicMock()
    service = GrnLinkService(MagicMock(), po_repo)

    linked_id, status = await service.resolve_po_for_number(None)

    assert linked_id is None
    assert status == "UNLINKED"
    po_repo.find_by_po_number.assert_not_called()


@pytest.mark.asyncio
async def test_manual_link_grn_success():
    grn_id = uuid4()
    po_id = uuid4()
    grn = SimpleNamespace(
        id=grn_id,
        po_number="PO-1",
        po_id=None,
        status="UNLINKED",
    )
    purchase_order = SimpleNamespace(id=po_id, po_number="PO-1")

    grn_repo = MagicMock()
    grn_repo.get_by_id = AsyncMock(return_value=grn)
    grn_repo.update_grn = AsyncMock(return_value=grn)
    grn_repo.db = MagicMock()
    grn_repo.db.flush = AsyncMock()

    po_repo = MagicMock()
    po_repo.get_by_id = AsyncMock(return_value=purchase_order)

    service = GrnLinkService(grn_repo, po_repo)
    result = await service.manual_link_grn(grn_id=grn_id, po_id=po_id)

    assert result["linked"] is True
    assert result["status"] == "LINKED"
    assert grn.po_id == po_id
    assert grn.status == "LINKED"


@pytest.mark.asyncio
async def test_manual_link_grn_not_found():
    grn_repo = MagicMock()
    grn_repo.get_by_id = AsyncMock(return_value=None)
    service = GrnLinkService(grn_repo, MagicMock())

    with pytest.raises(GoodsReceiptNoteNotFoundException):
        await service.manual_link_grn(grn_id=uuid4(), po_id=uuid4())


@pytest.mark.asyncio
async def test_manual_link_po_not_found():
    grn_repo = MagicMock()
    grn_repo.get_by_id = AsyncMock(
        return_value=SimpleNamespace(id=uuid4(), po_number=None, po_id=None)
    )
    po_repo = MagicMock()
    po_repo.get_by_id = AsyncMock(return_value=None)
    service = GrnLinkService(grn_repo, po_repo)

    with pytest.raises(PurchaseOrderNotFoundException):
        await service.manual_link_grn(grn_id=uuid4(), po_id=uuid4())
