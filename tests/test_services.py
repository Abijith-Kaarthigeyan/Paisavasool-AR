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


def test_get_fallback_extraction_user_scenario():
    from src.control.agents.invoice_extraction_agent import get_fallback_extraction

    raw_text = """TECHSUPPLY SOLUTIONS PRIVATE LIMITED
GSTIN: 33ABCDE1234F1Z5
TAX INVOICE
Invoice Number: 7821
Issue Date: 10-Jun-2026
Due Date: 10-Jul-2026
Customer Details
Company Name: Infosys Limited
Email: accounts.payable@infosys.com
Phone: +91 80 2852 0261
Product Quantity Amount
Dell Latitude 7450 Laptop 8 n92,000 n736,000
Dell 24-inch Monitor 12 n14,500 n174,000
Wireless Mouse 20 n1,200 n24,000
Subtotal n934,000
Tax (GST 18%) n168,120
Total Amount n1,102,120"""

    result = get_fallback_extraction(raw_text)

    assert result["invoice_number"] == "7821"
    assert result["customer_name"] == "Infosys Limited"
    assert result["invoice_date"] == "10-Jun-2026"
    assert result["due_date"] == "10-Jul-2026"
    assert result["currency"] == "INR"
    assert result["customer_email"] == "accounts.payable@infosys.com"
    assert result["customer_phone"] == "+91 80 2852 0261"
    assert result["subtotal_amount"] == 934000.0
    assert result["tax_amount"] == 168120.0
    assert result["total_amount"] == 1102120.0

    items = result["invoice_items"]
    assert len(items) == 3

    assert items[0]["description"] == "Dell Latitude 7450 Laptop"
    assert items[0]["quantity"] == 8.0
    assert items[0]["unit_price"] == 92000.0
    assert items[0]["amount"] == 736000.0

    assert items[1]["description"] == "Dell 24-inch Monitor"
    assert items[1]["quantity"] == 12.0
    assert items[1]["unit_price"] == 14500.0
    assert items[1]["amount"] == 174000.0

    assert items[2]["description"] == "Wireless Mouse"
    assert items[2]["quantity"] == 20.0
    assert items[2]["unit_price"] == 1200.0
    assert items[2]["amount"] == 24000.0


@pytest.mark.asyncio
async def test_generate_next_customer_code_ignores_non_numeric():
    from unittest.mock import AsyncMock, MagicMock

    from src.data.repositories.customer_repository import CustomerRepository

    db_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [
        "CUST-000001",
        "CUST-UNKNOWN",
        "CUST-000042",
        "CUST-9999999",
    ]
    db_session.execute.return_value = mock_result

    repo = CustomerRepository(db_session)
    next_code = await repo.generate_next_customer_code()

    assert next_code == "CUST-000043"


@pytest.mark.asyncio
async def test_generate_next_customer_code_empty_db():
    from unittest.mock import AsyncMock, MagicMock

    from src.data.repositories.customer_repository import CustomerRepository

    db_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    db_session.execute.return_value = mock_result

    repo = CustomerRepository(db_session)
    next_code = await repo.generate_next_customer_code()

    assert next_code == "CUST-000001"
