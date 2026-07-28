from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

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
    batch_file_id: UUID | None = None
    review_reason: ReviewReason
    status: ReviewStatus
    assigned_to: UUID | None
    created_at: datetime

    class Config:
        from_attributes = True


class ReviewQueueListResponse(BaseModel):
    items: list[ReviewQueueResponse]


class DuplicateReviewContextResponse(BaseModel):
    review_id: UUID
    batch_id: UUID
    batch_file_id: UUID | None
    status: ReviewStatus
    review_reason: ReviewReason
    current_version: int
    invoice_id: UUID
    invoice_number: str
    current_invoice: dict[str, object]
    proposed_invoice: dict[str, object]
    has_changes: bool


class DuplicateReviewApproveRequest(BaseModel):
    notes: str | None = None


class DuplicateReviewEditRequest(BaseModel):
    amended_invoice_json: dict[str, object] = Field(
        ..., description="Edited invoice payload"
    )
    notes: str | None = None


class DuplicateReviewRejectRequest(BaseModel):
    notes: str | None = None
