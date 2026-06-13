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


@pytest.mark.asyncio
async def test_resolve_customer_extracts_contact_info():
    from unittest.mock import AsyncMock

    from src.core.services.customer_resolution_service import CustomerResolutionService

    customer_repo = AsyncMock()
    customer_repo.get_by_name.return_value = None
    customer_repo.get_by_alias.return_value = None

    mock_customer = AsyncMock()
    mock_customer.id = "dummy-id"
    mock_customer.customer_name = "TEST CORP"
    customer_repo.create_customer.return_value = mock_customer

    service = CustomerResolutionService(customer_repo)
    customer, created = await service.resolve_customer(
        raw_customer_name="Test Corp",
        email="billing@testcorp.com",
        phone="+12345678",
        billing_address="123 Corporate Way",
    )

    assert created is True
    assert customer.customer_name == "TEST CORP"
    customer_repo.create_customer.assert_called_once_with(
        customer_name="TEST CORP",
        email="billing@testcorp.com",
        phone="+12345678",
        billing_address="123 Corporate Way",
    )


@pytest.mark.asyncio
async def test_resolve_customer_updates_existing_blank_fields():
    from unittest.mock import AsyncMock, MagicMock

    from src.core.services.customer_resolution_service import CustomerResolutionService
    from src.data.models.postgres.customer import Customer

    customer_repo = AsyncMock()
    existing_customer = MagicMock(spec=Customer)
    existing_customer.id = "existing-id"
    existing_customer.customer_name = "TEST CORP"
    existing_customer.email = None
    existing_customer.phone = None
    existing_customer.billing_address = None

    customer_repo.get_by_name.return_value = existing_customer
    customer_repo.db = AsyncMock()

    service = CustomerResolutionService(customer_repo)
    customer, created = await service.resolve_customer(
        raw_customer_name="Test Corp",
        email="updated@testcorp.com",
        phone="+999999",
        billing_address="456 Main St",
    )

    assert created is False
    assert customer.email == "updated@testcorp.com"
    assert customer.phone == "+999999"
    assert customer.billing_address == "456 Main St"
    customer_repo.db.flush.assert_called_once()
