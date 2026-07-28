"""Unit tests for GrnCreationService auto-link status paths."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.core.services.grn_creation_service import GrnCreationService
from src.core.services.grn_link_service import GrnLinkService


@pytest.mark.asyncio
async def test_create_grn_linked_when_unique_po():
    po_id = uuid4()
    created = SimpleNamespace(
        id=uuid4(),
        grn_number="GRN-1",
        po_number="PO-1",
        po_id=po_id,
        status="LINKED",
    )
    grn_repo = MagicMock()
    grn_repo.create_grn = AsyncMock(return_value=created)

    link_service = MagicMock(spec=GrnLinkService)
    link_service.resolve_po_for_number = AsyncMock(return_value=(po_id, "LINKED"))

    service = GrnCreationService(grn_repo, link_service)
    result = await service.create_grn(
        grn_number="GRN-1",
        grn_date=date(2026, 7, 1),
        po_number="PO-1",
        batch_id=uuid4(),
    )

    assert result.status == "LINKED"
    assert result.po_id == po_id
    grn_repo.create_grn.assert_awaited_once()
    kwargs = grn_repo.create_grn.await_args.kwargs
    assert kwargs["status"] == "LINKED"
    assert kwargs["po_id"] == po_id


@pytest.mark.asyncio
async def test_create_grn_unlinked_when_no_po_match():
    created = SimpleNamespace(
        id=uuid4(),
        grn_number="GRN-2",
        po_number="PO-MISSING",
        po_id=None,
        status="UNLINKED",
    )
    grn_repo = MagicMock()
    grn_repo.create_grn = AsyncMock(return_value=created)

    link_service = MagicMock(spec=GrnLinkService)
    link_service.resolve_po_for_number = AsyncMock(return_value=(None, "UNLINKED"))

    service = GrnCreationService(grn_repo, link_service)
    result = await service.create_grn(
        grn_number="GRN-2",
        grn_date=date(2026, 7, 1),
        po_number="PO-MISSING",
    )

    assert result.status == "UNLINKED"
    assert result.po_id is None
    kwargs = grn_repo.create_grn.await_args.kwargs
    assert kwargs["status"] == "UNLINKED"
    assert kwargs["po_id"] is None


@pytest.mark.asyncio
async def test_create_grn_unlinked_when_ambiguous_po():
    created = SimpleNamespace(
        id=uuid4(),
        grn_number="GRN-3",
        po_number="PO-DUP",
        po_id=None,
        status="UNLINKED",
    )
    grn_repo = MagicMock()
    grn_repo.create_grn = AsyncMock(return_value=created)

    link_service = MagicMock(spec=GrnLinkService)
    link_service.resolve_po_for_number = AsyncMock(return_value=(None, "UNLINKED"))

    service = GrnCreationService(grn_repo, link_service)
    result = await service.create_grn(
        grn_number="GRN-3",
        grn_date=date(2026, 7, 1),
        po_number="PO-DUP",
    )

    assert result.status == "UNLINKED"
    kwargs = grn_repo.create_grn.await_args.kwargs
    assert kwargs["status"] == "UNLINKED"
