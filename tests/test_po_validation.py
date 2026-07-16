"""Unit tests for purchase order validation."""

import pytest

from src.core.exceptions.business_exceptions import ValidationException
from src.core.services.validation_service import ValidationService


def test_validate_purchase_order_success() -> None:
    ValidationService.validate_purchase_order(
        {
            "po_number": "PO-100",
            "customer_name": "Acme Corp",
            "po_date": "2026-01-15",
            "currency": "INR",
            "subtotal_amount": 1000.0,
            "tax_amount": 180.0,
            "total_amount": 1180.0,
            "po_items": [],
        }
    )


def test_validate_purchase_order_requires_po_number() -> None:
    with pytest.raises(ValidationException, match="PO number is required"):
        ValidationService.validate_purchase_order(
            {
                "po_number": "",
                "customer_name": "Acme Corp",
                "po_date": "2026-01-15",
                "currency": "INR",
                "subtotal_amount": 1000.0,
                "tax_amount": 0.0,
                "total_amount": 1000.0,
            }
        )
