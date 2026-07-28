from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CollectionActivityCreate(BaseModel):
    """Payload to record a manual collection activity."""

    activity_type: str = Field(
        ...,
        description="Type of collection activity (e.g. EMAIL_SENT, CALL_MADE, FOLLOW_UP)",
    )
    notes: str | None = Field(None, description="Optional notes detailing the activity")


class CollectionActivityResponse(BaseModel):
    """Schema representing a collection activity log."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    collection_case_id: UUID
    activity_type: str
    notes: str | None
    performed_by: UUID | None
    created_at: datetime


class PaymentPromiseCreate(BaseModel):
    """Payload to record a promise to pay."""

    promised_amount: float | None = Field(
        None, gt=0, description="Amount customer has promised to pay"
    )
    promised_date: date = Field(
        ..., description="Target date by which payment is promised"
    )


class PaymentPromiseResponse(BaseModel):
    """Schema representing a customer promise to pay."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    collection_case_id: UUID
    promised_amount: float
    promised_date: date
    status: str
    created_at: datetime
    updated_at: datetime


class ReassignPayload(BaseModel):
    """Payload to reassign a collection case."""

    new_associate_id: UUID = Field(
        ..., description="The user ID of the new associate to assign the case to"
    )


class OverrideStatusPayload(BaseModel):
    """Payload to override status of a collection case."""

    new_status: str = Field(..., description="The target collection status override")


class CollectionCaseResponse(BaseModel):
    """Schema representing a collections case."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    invoice_id: UUID
    customer_id: UUID
    outstanding_amount_snapshot: float
    aging_bucket: str
    priority: str
    status: str
    assigned_to: UUID | None
    opened_at: datetime
    closed_at: datetime | None
    manager_id: UUID | None
    escalated_to_manager_id: UUID | None
    escalated_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ReminderHistoryResponse(BaseModel):
    """Schema representing generated reminder history."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    collection_case_id: UUID
    template_id: UUID
    reminder_number: int
    subject: str
    body: str
    status: str
    scheduled_at: datetime
    sent_to: str
    sent_at: datetime | None
    gmail_message_id: str | None = None
    gmail_thread_id: str | None = None
    rfc_message_id: str | None = None
    created_at: datetime


class CollectionCaseDetailResponse(CollectionCaseResponse):
    """Detailed collections case response with associated activities, promises, and reminders."""

    activities: list[CollectionActivityResponse] = []
    promises: list[PaymentPromiseResponse] = []
    reminders: list[ReminderHistoryResponse] = []


class AgingSummaryResponse(BaseModel):
    """Schema representing summary of outstanding amounts grouped by aging bucket."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    outstanding_amount: float = Field(
        0.0, description="Total active outstanding amount"
    )
    current_amount: float = Field(0.0, alias="CURRENT")
    overdue_0_30: float = Field(0.0, alias="0-30")
    overdue_31_60: float = Field(0.0, alias="31-60")
    overdue_61_90: float = Field(0.0, alias="61-90")
    overdue_90_plus: float = Field(0.0, alias="90_PLUS")


class CollectionsAnalyticsResponse(BaseModel):
    """Schema representing Collections dashboard metrics."""

    open_cases: int
    escalated_cases: int
    broken_promises: int
    collected_amount: float
    collection_effectiveness: float
