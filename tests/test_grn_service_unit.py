"""Unit tests for GrnService list/query helpers."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.core.services.grn_service import GrnService


@pytest.mark.asyncio
async def test_list_grns_forwards_filters():
    grn_repo = MagicMock()
    expected = ([SimpleNamespace(id=uuid4())], 1)
    grn_repo.list_grns = AsyncMock(return_value=expected)
    service = GrnService(grn_repo)

    result = await service.list_grns(
        status="UNLINKED",
        search="GRN-1",
        limit=50,
        offset=10,
    )

    assert result == expected
    grn_repo.list_grns.assert_awaited_once_with(
        status="UNLINKED",
        search="GRN-1",
        grn_date_from=None,
        grn_date_to=None,
        sort_by=None,
        sort_order=None,
        limit=50,
        offset=10,
    )


@pytest.mark.asyncio
async def test_get_linked_grn_counts_forwards_to_repository():
    po_ids = [uuid4(), uuid4()]
    po_repo = MagicMock()
    po_repo.count_linked_grns_by_po_ids = AsyncMock(
        return_value={po_ids[0]: 2, po_ids[1]: 0}
    )
    invoice_repo = MagicMock()

    from src.core.services.purchase_order_service import PurchaseOrderService

    service = PurchaseOrderService(po_repo, invoice_repo)
    counts = await service.get_linked_grn_counts(po_ids)

    assert counts[po_ids[0]] == 2
    assert counts[po_ids[1]] == 0
    po_repo.count_linked_grns_by_po_ids.assert_awaited_once_with(po_ids)
