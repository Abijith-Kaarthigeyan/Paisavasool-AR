from datetime import date
from typing import Any

from src.core.exceptions.business_exceptions import ValidationException
from src.observability.logging.logger import logger


class ValidationService:
    @staticmethod
    def validate_invoice(invoice_data: dict[str, Any]) -> None:
        """Validates structured invoice data based on business rules.

        Args:
            invoice_data: The dictionary of invoice data to validate.

        Raises:
            ValidationException: If any validation rule is violated.
        """
        # 1. Invoice Number
        invoice_number = invoice_data.get("invoice_number")
        if not invoice_number:
            raise ValidationException("Invoice number is required.")
        if not isinstance(invoice_number, str) or not invoice_number.startswith("INV-"):
            raise ValidationException(
                f"Invoice number format is invalid: {invoice_number}"
            )

        # 2. Customer
        customer_name = invoice_data.get("customer_name")
        if not customer_name or not str(customer_name).strip():
            raise ValidationException("Customer name is required.")

        # 3. Currency
        currency = invoice_data.get("currency")
        if not currency:
            raise ValidationException("Currency is required.")
        if currency not in {"INR", "USD", "EUR", "GBP"}:
            raise ValidationException(f"Unsupported currency: {currency}")

        # 4. Dates
        invoice_date_val = invoice_data.get("invoice_date")
        due_date_val = invoice_data.get("due_date")
        if not invoice_date_val:
            raise ValidationException("Invoice date is required.")
        if not due_date_val:
            raise ValidationException("Due date is required.")

        # Convert strings to date objects if they are strings
        def parse_date(d: Any) -> date:
            if isinstance(d, date):
                return d
            if isinstance(d, str):
                try:
                    # ISO format parsing
                    return date.fromisoformat(d)
                except ValueError as err:
                    # Try common parsing formats or raise
                    raise ValidationException(f"Invalid date format: {d}") from err
            raise ValidationException(f"Invalid date type: {type(d)}")

        inv_date = parse_date(invoice_date_val)
        due_date = parse_date(due_date_val)

        if due_date < inv_date:
            raise ValidationException(
                f"Due date ({due_date}) cannot be before invoice date ({inv_date})."
            )

        # 5. Amounts
        total_amount = float(invoice_data.get("total_amount", 0.0))
        subtotal_amount = float(invoice_data.get("subtotal_amount", 0.0))
        tax_amount = float(invoice_data.get("tax_amount", 0.0))

        if total_amount <= 0:
            raise ValidationException("Invoice total amount must be greater than 0.")

        # 6. Items or Subtotal check
        items = invoice_data.get("invoice_items", [])
        if not items and subtotal_amount <= 0:
            raise ValidationException(
                "Either invoice_items or subtotal_amount must be present and non-zero."
            )

        # 7. Total Validation
        if items:
            item_sum = sum(float(item.get("amount", 0.0)) for item in items)
            # Compare with epsilon of 0.01 to avoid float rounding issues
            if abs((item_sum + tax_amount) - total_amount) >= 0.01:
                logger.warning(
                    "Total amount mismatch: items sum (%f) + tax (%f) != total (%f)",
                    item_sum,
                    tax_amount,
                    total_amount,
                )
                raise ValidationException(
                    f"Sum of items ({item_sum}) + tax ({tax_amount}) does not equal total amount ({total_amount})."
                )
        else:
            if abs((subtotal_amount + tax_amount) - total_amount) >= 0.01:
                logger.warning(
                    "Total amount mismatch: subtotal (%f) + tax (%f) != total (%f)",
                    subtotal_amount,
                    tax_amount,
                    total_amount,
                )
                raise ValidationException(
                    f"Subtotal ({subtotal_amount}) + tax ({tax_amount}) does not equal total amount ({total_amount})."
                )

    @staticmethod
    def validate_purchase_order(po_data: dict[str, Any]) -> None:
        """Validates structured purchase order data based on business rules."""
        po_number = po_data.get("po_number")
        if not po_number or not str(po_number).strip():
            raise ValidationException("PO number is required.")

        customer_name = po_data.get("customer_name")
        if not customer_name or not str(customer_name).strip():
            raise ValidationException("Customer name is required.")

        currency = po_data.get("currency")
        if not currency:
            raise ValidationException("Currency is required.")
        if currency not in {"INR", "USD", "EUR", "GBP"}:
            raise ValidationException(f"Unsupported currency: {currency}")

        po_date_val = po_data.get("po_date")
        if not po_date_val:
            raise ValidationException("PO date is required.")

        def parse_date(d: Any) -> date:
            if isinstance(d, date):
                return d
            if isinstance(d, str):
                try:
                    return date.fromisoformat(d)
                except ValueError as err:
                    raise ValidationException(f"Invalid date format: {d}") from err
            raise ValidationException(f"Invalid date type: {type(d)}")

        po_date = parse_date(po_date_val)

        requested_delivery_date_val = po_data.get("requested_delivery_date")
        if requested_delivery_date_val:
            requested_delivery_date = parse_date(requested_delivery_date_val)
            if requested_delivery_date < po_date:
                raise ValidationException(
                    "Requested delivery date cannot be before the PO date."
                )

        total_amount = float(po_data.get("total_amount", 0.0))
        subtotal_amount = float(po_data.get("subtotal_amount", 0.0))
        tax_amount = float(po_data.get("tax_amount", 0.0))

        if total_amount <= 0:
            raise ValidationException("PO total amount must be greater than 0.")

        items = po_data.get("po_items", [])
        if not items and subtotal_amount <= 0:
            raise ValidationException(
                "Either po_items or subtotal_amount must be present and non-zero."
            )

        if items:
            item_sum = sum(float(item.get("amount", 0.0)) for item in items)
            if abs((item_sum + tax_amount) - total_amount) >= 0.01:
                raise ValidationException(
                    f"Sum of items ({item_sum}) + tax ({tax_amount}) does not equal total amount ({total_amount})."
                )
        elif abs((subtotal_amount + tax_amount) - total_amount) >= 0.01:
            raise ValidationException(
                f"Subtotal ({subtotal_amount}) + tax ({tax_amount}) does not equal total amount ({total_amount})."
            )

    @staticmethod
    def validate_grn(grn_data: dict[str, Any]) -> None:
        """Validates structured goods receipt note data based on business rules."""
        grn_number = grn_data.get("grn_number")
        if not grn_number or not str(grn_number).strip():
            raise ValidationException("GRN number is required.")

        grn_date_val = grn_data.get("grn_date")
        if not grn_date_val:
            raise ValidationException("GRN date is required.")

        def parse_date(d: Any) -> date:
            if isinstance(d, date):
                return d
            if isinstance(d, str):
                try:
                    return date.fromisoformat(d)
                except ValueError as err:
                    raise ValidationException(f"Invalid date format: {d}") from err
            raise ValidationException(f"Invalid date type: {type(d)}")

        parse_date(grn_date_val)

        items = grn_data.get("grn_items") or []
        for item in items:
            description = item.get("description") if isinstance(item, dict) else None
            if not description or not str(description).strip():
                raise ValidationException("GRN item description is required.")
            try:
                quantity = float(item.get("quantity", 0.0))
            except (TypeError, ValueError) as err:
                raise ValidationException("GRN item quantity must be numeric.") from err
            if quantity <= 0:
                raise ValidationException("GRN item quantity must be greater than 0.")

    @staticmethod
    def validate_payment(payment_data: dict[str, Any]) -> None:
        """Validates payment extraction data based on business rules.

        Args:
            payment_data: The dictionary of payment details to validate.

        Raises:
            ValidationException: If any validation rule is violated.
        """
        # 1. Payment Amount
        payment_amount = payment_data.get("payment_amount")
        if payment_amount is None:
            raise ValidationException("Payment amount is required.")
        try:
            amt = float(payment_amount)
        except (ValueError, TypeError) as e:
            raise ValidationException("Payment amount must be a valid number.") from e
        if amt <= 0:
            raise ValidationException("Payment amount must be greater than 0.")

        # 2. Customer or Invoice IDs present
        customer_name = payment_data.get("customer_name")
        invoice_ids = payment_data.get("invoice_ids", [])
        if not (customer_name and str(customer_name).strip()) and not invoice_ids:
            raise ValidationException(
                "Either customer name or invoice IDs must be present."
            )

        # 3. Invoice ID format & list check
        for inv_id in invoice_ids:
            if not isinstance(inv_id, str) or not inv_id.strip():
                raise ValidationException("Invoice ID must be a non-empty string.")

        # 4. Allocation totals valid
        allocations = payment_data.get("allocations", [])
        if allocations:
            total_allocated = 0.0
            for alloc in allocations:
                inv_id = alloc.get("invoice_id")
                alloc_amount = alloc.get("amount")
                if not inv_id:
                    raise ValidationException(
                        "Allocation must contain a valid invoice_id."
                    )
                if alloc_amount is None:
                    raise ValidationException("Allocation must contain a valid amount.")
                try:
                    total_allocated += float(alloc_amount)
                except (ValueError, TypeError) as e:
                    raise ValidationException(
                        "Allocation amount must be a valid number."
                    ) from e

            # Allow epsilon float precision difference
            if abs(total_allocated - amt) >= 0.01:
                raise ValidationException(
                    f"Sum of explicit allocations ({total_allocated}) does not equal payment amount ({amt})."
                )
