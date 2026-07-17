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


def test_validate_purchase_order_accepts_missing_requested_delivery_date() -> None:
    ValidationService.validate_purchase_order(
        {
            "po_number": "PO-100",
            "customer_name": "Acme Corp",
            "po_date": "2026-01-15",
            "currency": "INR",
            "subtotal_amount": 1000.0,
            "tax_amount": 0.0,
            "total_amount": 1000.0,
            "po_items": [],
        }
    )


def test_validate_purchase_order_accepts_valid_requested_delivery_date() -> None:
    ValidationService.validate_purchase_order(
        {
            "po_number": "PO-100",
            "customer_name": "Acme Corp",
            "po_date": "2026-01-15",
            "requested_delivery_date": "2026-02-01",
            "currency": "INR",
            "subtotal_amount": 1000.0,
            "tax_amount": 0.0,
            "total_amount": 1000.0,
            "po_items": [],
        }
    )


def test_validate_purchase_order_rejects_invalid_requested_delivery_date() -> None:
    with pytest.raises(ValidationException, match="Invalid date format"):
        ValidationService.validate_purchase_order(
            {
                "po_number": "PO-100",
                "customer_name": "Acme Corp",
                "po_date": "2026-01-15",
                "requested_delivery_date": "not-a-date",
                "currency": "INR",
                "subtotal_amount": 1000.0,
                "tax_amount": 0.0,
                "total_amount": 1000.0,
                "po_items": [],
            }
        )


def test_validate_purchase_order_rejects_requested_delivery_before_po_date() -> None:
    with pytest.raises(
        ValidationException,
        match="Requested delivery date cannot be before the PO date",
    ):
        ValidationService.validate_purchase_order(
            {
                "po_number": "PO-100",
                "customer_name": "Acme Corp",
                "po_date": "2026-01-15",
                "requested_delivery_date": "2026-01-10",
                "currency": "INR",
                "subtotal_amount": 1000.0,
                "tax_amount": 0.0,
                "total_amount": 1000.0,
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
