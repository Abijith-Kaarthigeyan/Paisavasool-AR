from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, computed_field

from src.schemas.customer import CustomerResponse
from src.schemas.invoice import InvoiceItemBase, SupportedCurrency

PurchaseOrderStatus = Literal["OPEN", "PARTIALLY_INVOICED", "FULLY_INVOICED"]


class PurchaseOrderItemResponse(InvoiceItemBase):
    id: UUID
    po_id: UUID
    created_at: datetime

    class Config:
        from_attributes = True


class ExtractedPurchaseOrderSchema(BaseModel):
    po_number: str
    customer_name: str
    po_date: str
    requested_delivery_date: str | None = None
    currency: SupportedCurrency = "INR"
    subtotal_amount: float
    tax_amount: float
    total_amount: float
    customer_email: str | None = None
    customer_phone: str | None = None
    customer_address: str | None = None
    po_items: list[InvoiceItemBase] = Field(default_factory=list)


class PurchaseOrderResponse(BaseModel):
    id: UUID
    po_number: str
    customer_id: UUID
    customer: CustomerResponse | None = None
    po_date: date
    requested_delivery_date: date | None = None
    currency: SupportedCurrency
    subtotal_amount: float
    tax_amount: float
    total_amount: float
    status: PurchaseOrderStatus
    linked_invoice_count: int = 0
    linked_grn_count: int = 0
    batch_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    source_file_path: str | None = Field(default=None, exclude=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def has_source_pdf(self) -> bool:
        return self.source_file_path is not None

    class Config:
        from_attributes = True


class PurchaseOrderListResponse(BaseModel):
    purchase_orders: list[PurchaseOrderResponse]
    total: int = 0


class PurchaseOrderSummary(BaseModel):
    """Slim PO summary for nesting on invoice detail responses."""

    id: UUID
    po_number: str
    po_date: date
    requested_delivery_date: date | None = None
    currency: SupportedCurrency
    total_amount: float
    status: PurchaseOrderStatus

    class Config:
        from_attributes = True


class LinkInvoiceRequest(BaseModel):
    invoice_id: UUID


class LinkInvoiceResponse(BaseModel):
    po_id: UUID
    invoice_id: UUID
    linked: bool
    po_status: PurchaseOrderStatus


def _rebuild_forward_refs() -> None:
    from src.schemas.invoice import InvoiceResponse

    InvoiceResponse.model_rebuild()


_rebuild_forward_refs()
