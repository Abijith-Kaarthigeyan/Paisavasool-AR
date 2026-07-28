from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.core.services.invoice_domain_service import InvoiceDomainService


@pytest.mark.asyncio
async def test_mark_partially_paid_with_zero_outstanding_marks_paid():
    invoice_id = uuid4()
    invoice = MagicMock()
    invoice.id = invoice_id
    invoice.invoice_number = "INV-4501"
    invoice.status = "PARTIALLY_PAID"
    invoice.outstanding_amount = 903435.0

    repo = AsyncMock()
    repo.get_by_id.return_value = invoice
    repo.update_invoice.return_value = invoice

    service = InvoiceDomainService(repo)
    result = await service.mark_partially_paid(invoice_id, 0.0)

    assert result.status == "PAID"
    assert result.outstanding_amount == 0.0
    repo.update_invoice.assert_awaited_once()


@pytest.mark.asyncio
async def test_mark_partially_paid_with_positive_outstanding_stays_partial():
    invoice_id = uuid4()
    invoice = MagicMock()
    invoice.id = invoice_id
    invoice.invoice_number = "INV-3998"
    invoice.status = "PENDING"
    invoice.outstanding_amount = 850815.0

    repo = AsyncMock()
    repo.get_by_id.return_value = invoice
    repo.update_invoice.return_value = invoice

    service = InvoiceDomainService(repo)
    result = await service.mark_partially_paid(invoice_id, 663835.0)

    assert result.status == "PARTIALLY_PAID"
    assert result.outstanding_amount == 663835.0
