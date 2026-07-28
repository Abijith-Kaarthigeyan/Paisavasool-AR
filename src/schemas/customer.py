from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr


class CustomerBase(BaseModel):
    customer_code: str
    customer_name: str
    email: EmailStr | None = None
    phone: str | None = None
    billing_address: str | None = None


class CustomerResponse(CustomerBase):
    id: UUID
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class CustomerAliasResponse(BaseModel):
    id: UUID
    customer_id: UUID
    alias_name: str
    created_at: datetime

    class Config:
        from_attributes = True


class CustomerInvoiceResponse(BaseModel):
    id: UUID
    invoice_number: str
    invoice_date: date
    due_date: date
    currency: str
    total_amount: float
    outstanding_amount: float
    status: str
    created_at: datetime

    class Config:
        from_attributes = True


class CustomerPaymentResponse(BaseModel):
    id: UUID
    payment_upload_id: UUID
    payment_reference: str | None = None
    payment_amount: float
    payment_date: date
    currency: str
    status: str
    created_at: datetime

    class Config:
        from_attributes = True


class CustomerCreditResponse(BaseModel):
    id: UUID
    payment_id: UUID
    credit_amount: float
    status: str
    created_at: datetime

    class Config:
        from_attributes = True


class CustomerDetailResponse(BaseModel):
    customer: CustomerResponse
    aliases: list[str]
    invoices: list[CustomerInvoiceResponse]
    payments: list[CustomerPaymentResponse]
    credits: list[CustomerCreditResponse]
