"""Unit tests for GRN validation and extraction schema."""

import pytest

from src.core.exceptions.business_exceptions import ValidationException
from src.core.services.validation_service import ValidationService
from src.schemas.goods_receipt_note import ExtractedGrnSchema


def test_validate_grn_success() -> None:
    ValidationService.validate_grn(
        {
            "grn_number": "GRN-100",
            "grn_date": "2026-01-15",
            "po_number": "PO-100",
            "notes": "All good",
            "grn_items": [{"description": "Widget", "quantity": 2.0}],
        }
    )


def test_validate_grn_success_without_items() -> None:
    ValidationService.validate_grn(
        {
            "grn_number": "GRN-101",
            "grn_date": "2026-01-15",
            "po_number": None,
            "grn_items": [],
        }
    )


def test_validate_grn_requires_grn_number() -> None:
    with pytest.raises(ValidationException, match="GRN number is required"):
        ValidationService.validate_grn(
            {
                "grn_number": "",
                "grn_date": "2026-01-15",
            }
        )


def test_validate_grn_requires_date() -> None:
    with pytest.raises(ValidationException, match="GRN date is required"):
        ValidationService.validate_grn(
            {
                "grn_number": "GRN-100",
                "grn_date": None,
            }
        )


def test_validate_grn_rejects_invalid_item_quantity() -> None:
    with pytest.raises(ValidationException, match="quantity must be greater than 0"):
        ValidationService.validate_grn(
            {
                "grn_number": "GRN-100",
                "grn_date": "2026-01-15",
                "grn_items": [{"description": "Widget", "quantity": 0}],
            }
        )


def test_extracted_grn_schema_lean_fields() -> None:
    schema = ExtractedGrnSchema(
        grn_number="GRN-1",
        grn_date="2026-07-01",
        po_number="PO-99",
        notes="Damaged carton",
        grn_items=[{"description": "Bolt", "quantity": 10}],
    )
    assert schema.grn_number == "GRN-1"
    assert schema.po_number == "PO-99"
    assert len(schema.grn_items) == 1
    assert schema.grn_items[0].quantity == 10
