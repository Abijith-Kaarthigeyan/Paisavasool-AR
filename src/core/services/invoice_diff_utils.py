"""Utilities to compare invoice snapshots for duplicate upload review."""

from __future__ import annotations

from typing import Any


def _pick(data: dict[str, Any], keys: list[str]) -> Any:
    for key in keys:
        value = data.get(key)
        if value is not None and value != "":
            return value
    return None


def _to_float(value: Any, fallback: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _line_item_key(description: str, index: int) -> str:
    normalized = description.lower().strip()
    return normalized or f"__row_{index}"


def _normalize_line_items(raw_items: list[Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        description = str(
            _pick(item, ["description", "product_name", "name", "product"]) or ""
        )
        quantity = _to_float(item.get("quantity") or item.get("qty"))
        unit_price = _to_float(
            item.get("unit_price") or item.get("rate") or item.get("price")
        )
        amount = _to_float(
            item.get("amount") or item.get("total") or item.get("line_total"),
            quantity * unit_price,
        )
        normalized.append(
            {
                "key": _line_item_key(description, index),
                "description": description or "Item",
                "quantity": quantity,
                "unit_price": unit_price,
                "amount": amount,
            }
        )
    return normalized


def normalize_invoice_from_record(data: dict[str, Any]) -> dict[str, Any]:
    raw_items = data.get("items") or data.get("invoice_items") or []
    if not isinstance(raw_items, list):
        raw_items = []
    return {
        "invoice_number": str(_pick(data, ["invoice_number", "invoiceNumber"]) or ""),
        "customer_name": str(_pick(data, ["customer_name", "customerName"]) or ""),
        "invoice_date": str(
            _pick(data, ["invoice_date", "issue_date", "invoiceDate"]) or ""
        ),
        "due_date": str(_pick(data, ["due_date", "dueDate"]) or ""),
        "subtotal_amount": _to_float(_pick(data, ["subtotal_amount", "subtotal"])),
        "tax_amount": _to_float(_pick(data, ["tax_amount", "tax", "tax_total"])),
        "total_amount": _to_float(_pick(data, ["total_amount", "total"])),
        "outstanding_amount": _to_float(
            _pick(data, ["outstanding_amount", "outstanding"])
        ),
        "currency": str(_pick(data, ["currency"]) or "INR"),
        "items": _normalize_line_items(raw_items),
    }


def normalize_invoice_from_db(
    invoice: Any,
    items: list[Any],
    *,
    customer_name: str = "",
) -> dict[str, Any]:
    return {
        "invoice_number": invoice.invoice_number,
        "customer_name": customer_name,
        "invoice_date": invoice.invoice_date.isoformat()
        if hasattr(invoice.invoice_date, "isoformat")
        else str(invoice.invoice_date),
        "due_date": invoice.due_date.isoformat()
        if hasattr(invoice.due_date, "isoformat")
        else str(invoice.due_date),
        "subtotal_amount": float(invoice.subtotal_amount),
        "tax_amount": float(invoice.tax_amount),
        "total_amount": float(invoice.total_amount),
        "outstanding_amount": float(invoice.outstanding_amount),
        "currency": invoice.currency,
        "items": [
            {
                "key": _line_item_key(item.description, index),
                "description": item.description or "Item",
                "quantity": float(item.quantity),
                "unit_price": float(item.unit_price),
                "amount": float(item.amount),
            }
            for index, item in enumerate(items)
        ],
    }


def _line_items_equal(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return (
        a["description"] == b["description"]
        and a["quantity"] == b["quantity"]
        and a["unit_price"] == b["unit_price"]
        and a["amount"] == b["amount"]
    )


def invoice_has_changes(current: dict[str, Any], proposed: dict[str, Any]) -> bool:
    """Returns True when scalar fields or line items differ between invoices."""
    scalar_fields = [
        "invoice_date",
        "due_date",
        "subtotal_amount",
        "tax_amount",
        "total_amount",
    ]
    for field in scalar_fields:
        if field.endswith("_amount"):
            if _to_float(current.get(field)) != _to_float(proposed.get(field)):
                return True
        elif str(current.get(field, "")) != str(proposed.get(field, "")):
            return True

    current_by_key = {item["key"]: item for item in current.get("items", [])}
    proposed_by_key = {item["key"]: item for item in proposed.get("items", [])}
    all_keys = set(current_by_key) | set(proposed_by_key)

    for key in all_keys:
        current_item = current_by_key.get(key)
        proposed_item = proposed_by_key.get(key)
        if current_item and proposed_item:
            if not _line_items_equal(current_item, proposed_item):
                return True
        elif current_item or proposed_item:
            return True
    return False


def build_upload_amend_payload(
    invoice_json: dict[str, Any],
    *,
    change_reason: str,
    created_by: str,
) -> dict[str, Any]:
    """Maps proposed upload JSON to AR amend request body."""
    items = invoice_json.get("items") or invoice_json.get("invoice_items") or []
    return {
        "subtotal_amount": float(invoice_json.get("subtotal_amount", 0)),
        "tax_amount": float(invoice_json.get("tax_amount", 0)),
        "total_amount": float(invoice_json.get("total_amount", 0)),
        "invoice_date": invoice_json.get("invoice_date"),
        "due_date": invoice_json.get("due_date"),
        "currency": invoice_json.get("currency"),
        "items": [
            {
                "description": str(
                    item.get("description") or item.get("product_name") or ""
                ),
                "quantity": float(item.get("quantity", 0)),
                "unit_price": float(item.get("unit_price", 0)),
                "amount": float(item.get("amount", item.get("line_amount", 0))),
            }
            for item in items
        ],
        "change_reason": change_reason,
        "change_source": "UPLOAD_AMENDMENT",
        "created_by": created_by,
    }
