from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from src.schemas.customer import CustomerResponse

if TYPE_CHECKING:
    from src.schemas.purchase_order import PurchaseOrderSummary

SupportedCurrency = Literal["INR", "USD", "EUR", "GBP"]
InvoiceStatus = Literal[
    "PENDING", "PARTIALLY_PAID", "PAID", "OVERDUE", "DISPUTED", "CANCELLED", "DRAFT"
]


class InvoiceItemBase(BaseModel):
    description: str
    quantity: float
    unit_price: float
    amount: float


class InvoiceItemResponse(InvoiceItemBase):
    id: UUID
    invoice_id: UUID
    created_at: datetime

    class Config:
        from_attributes = True


class ExtractedInvoiceSchema(BaseModel):
    invoice_number: str
    customer_name: str
    invoice_date: str
    due_date: str
    currency: SupportedCurrency = "INR"
    subtotal_amount: float
    tax_amount: float
    total_amount: float
    po_number: str | None = None
    customer_email: str | None = None
    customer_phone: str | None = None
    customer_address: str | None = None
    invoice_items: list[InvoiceItemBase] = Field(default_factory=list)


class InvoiceBase(BaseModel):
    invoice_number: str
    invoice_date: date
    due_date: date
    currency: SupportedCurrency
    subtotal_amount: float
    tax_amount: float
    total_amount: float
    outstanding_amount: float
    status: InvoiceStatus


class InvoiceResponse(InvoiceBase):
    id: UUID
    customer_id: UUID
    customer: CustomerResponse | None = None
    batch_id: UUID
    po_number: str | None = None
    po_id: UUID | None = None
    purchase_order: PurchaseOrderSummary | None = None
    current_version: int = 1
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class InvoiceAmendItemRequest(BaseModel):
    description: str
    quantity: float
    unit_price: float
    amount: float


class InvoiceAmendRequest(BaseModel):
    subtotal_amount: float
    tax_amount: float
    total_amount: float
    invoice_date: str | None = None
    due_date: str | None = None
    currency: SupportedCurrency | None = None
    items: list[InvoiceAmendItemRequest] = Field(default_factory=list)
    change_reason: str | None = None
    change_source: str = "DISPUTE_AMENDMENT"
    dispute_id: UUID | None = None
    recommendation_id: UUID | None = None
    created_by: str = "dispute-service"


class InvoiceAmendResponse(BaseModel):
    invoice_id: UUID
    invoice_number: str
    version: int
    total_amount: float
    outstanding_amount: float
    status: InvoiceStatus
    paid_amount: float
    credit_amount: float = 0.0
    customer_credit_id: str | None = None


class InvoiceVersionSummary(BaseModel):
    version_number: int
    change_reason: str | None = None
    change_source: str
    dispute_id: str | None = None
    recommendation_id: str | None = None
    created_by: str | None = None
    created_at: str
    is_current: bool


class InvoiceVersionListResponse(BaseModel):
    versions: list[InvoiceVersionSummary]


class InvoiceVersionDetailResponse(BaseModel):
    version_number: int
    invoice_snapshot: dict[str, object]
    items_snapshot: list[object]
    change_reason: str | None = None
    change_source: str | None = None
    dispute_id: str | None = None
    recommendation_id: str | None = None
    created_by: str | None = None
    created_at: str | None = None
    is_current: bool


class InvoiceListResponse(BaseModel):
    invoices: list[InvoiceResponse]
    total: int = 0
