import pytest

from src.core.exceptions.business_exceptions import ValidationException
from src.core.services.normalization_service import NormalizationService
from src.core.services.validation_service import ValidationService


def test_normalize_invoice_number():
    assert NormalizationService.normalize_invoice_number("INV1001") == "INV-1001"
    assert NormalizationService.normalize_invoice_number("INV/1001") == "INV-1001"
    assert NormalizationService.normalize_invoice_number("inv1001") == "INV-1001"
    assert NormalizationService.normalize_invoice_number("INV 1001") == "INV-1001"
    # Fallback/default handling
    assert NormalizationService.normalize_invoice_number("1001") == "INV-1001"


def test_normalize_customer_name():
    assert NormalizationService.normalize_customer_name("ABC PRIVATE LIMITED") == "ABC"
    assert NormalizationService.normalize_customer_name("ABC PVT LTD") == "ABC"
    assert NormalizationService.normalize_customer_name("ABC LIMITED") == "ABC"
    assert NormalizationService.normalize_customer_name("XYZ LLP") == "XYZ"
    assert NormalizationService.normalize_customer_name("Acme Corporation") == "ACME"
    assert NormalizationService.normalize_customer_name("Acme Corp") == "ACME CORP"
    assert (
        NormalizationService.normalize_customer_name("Paisa Vasool Inc")
        == "PAISA VASOOL"
    )


def test_validation_service_valid():
    valid_invoice = {
        "invoice_number": "INV-1001",
        "customer_name": "ABC",
        "invoice_date": "2026-01-01",
        "due_date": "2026-01-31",
        "currency": "INR",
        "subtotal_amount": 80000.0,
        "tax_amount": 14400.0,
        "total_amount": 94400.0,
        "invoice_items": [
            {
                "description": "Product A",
                "quantity": 1,
                "unit_price": 50000.0,
                "amount": 50000.0,
            },
            {
                "description": "Product B",
                "quantity": 1,
                "unit_price": 30000.0,
                "amount": 30000.0,
            },
        ],
    }
    # Should not raise exception
    ValidationService.validate_invoice(valid_invoice)


def test_validation_service_invalid_total():
    invalid_invoice = {
        "invoice_number": "INV-1001",
        "customer_name": "ABC",
        "invoice_date": "2026-01-01",
        "due_date": "2026-01-31",
        "currency": "INR",
        "subtotal_amount": 80000.0,
        "tax_amount": 14400.0,
        "total_amount": 90000.0,  # Incorrect total (should be 94400)
        "invoice_items": [
            {
                "description": "Product A",
                "quantity": 1,
                "unit_price": 50000.0,
                "amount": 50000.0,
            },
            {
                "description": "Product B",
                "quantity": 1,
                "unit_price": 30000.0,
                "amount": 30000.0,
            },
        ],
    }
    with pytest.raises(ValidationException) as exc_info:
        ValidationService.validate_invoice(invalid_invoice)
    assert (
        "total amount" in str(exc_info.value).lower()
        or "equal" in str(exc_info.value).lower()
    )


def test_validation_service_invalid_date():
    invalid_invoice = {
        "invoice_number": "INV-1001",
        "customer_name": "ABC",
        "invoice_date": "2026-01-31",
        "due_date": "2026-01-01",  # Due date before invoice date
        "currency": "INR",
        "subtotal_amount": 100.0,
        "tax_amount": 0.0,
        "total_amount": 100.0,
    }
    with pytest.raises(ValidationException) as exc_info:
        ValidationService.validate_invoice(invalid_invoice)
    assert (
        "before" in str(exc_info.value).lower()
        or "due date" in str(exc_info.value).lower()
    )
