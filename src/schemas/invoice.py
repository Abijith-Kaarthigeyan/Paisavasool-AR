from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from src.schemas.customer import CustomerResponse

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
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class InvoiceListResponse(BaseModel):
    invoices: list[InvoiceResponse]
