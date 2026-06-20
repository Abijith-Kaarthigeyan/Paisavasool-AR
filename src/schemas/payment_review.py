from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AllocationInput(BaseModel):
    """Input schema for manual invoice allocation during approval."""

    invoice_id: UUID
    amount: float = Field(..., gt=0)


class PaymentReviewApproveRequest(BaseModel):
    """Payload schema for approving a payment match."""

    resolved_customer_id: UUID | None = None
    explicit_allocations: list[AllocationInput] | None = None


class CustomerSuggestion(BaseModel):
    """Fuzzy matched customer suggestion with confidence score."""

    customer_id: UUID
    customer_name: str
    customer_code: str
    confidence: float


class PaymentReviewResponse(BaseModel):
    """Response schema for a payment review item."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    payment_id: UUID
    review_reason: str
    confidence: float
    status: str
    assigned_to: UUID | None
    created_at: datetime
    suggested_customer_id: UUID | None = None
    suggested_customer_name: str | None = None
    suggested_customer_code: str | None = None
    suggested_candidates: list[CustomerSuggestion] = []


class PaymentResponse(BaseModel):
    """Response schema for payment metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    payment_upload_id: UUID
    customer_id: UUID | None
    customer_name_original: str
    payment_reference: str | None
    payment_amount: float
    payment_date: date
    currency: str
    status: str
    created_at: datetime
