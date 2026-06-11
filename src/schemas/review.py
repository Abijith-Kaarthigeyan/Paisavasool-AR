from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

ReviewReason = Literal[
    "EXTRACTION_FAILED",
    "DUPLICATE_INVOICE",
    "INVALID_TOTAL",
    "INVALID_DATE",
    "CUSTOMER_NOT_FOUND",
    "VALIDATION_FAILED",
]
ReviewStatus = Literal["PENDING", "RESOLVED", "REJECTED"]


class ReviewQueueResponse(BaseModel):
    id: UUID
    batch_id: UUID
    invoice_id: UUID | None
    review_reason: ReviewReason
    status: ReviewStatus
    assigned_to: UUID | None
    created_at: datetime

    class Config:
        from_attributes = True


class ReviewQueueListResponse(BaseModel):
    items: list[ReviewQueueResponse]
