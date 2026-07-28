from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

BatchStatus = Literal[
    "UPLOADED", "PROCESSING", "COMPLETED", "PARTIAL_SUCCESS", "FAILED"
]
FileStatus = Literal["UPLOADED", "EXTRACTED", "FAILED", "IMPORTED", "PENDING_REVIEW"]


class BatchFileResponse(BaseModel):
    id: UUID
    batch_id: UUID
    file_name: str
    status: FileStatus
    error_message: str | None
    created_at: datetime

    class Config:
        from_attributes = True


class BatchResponse(BaseModel):
    id: UUID
    file_name: str
    total_files: int
    processed_files: int
    success_count: int
    failed_count: int
    pending_review_count: int = 0
    status: BatchStatus
    uploaded_by: UUID
    uploaded_at: datetime
    completed_at: datetime | None
    files: list[BatchFileResponse] = []

    class Config:
        from_attributes = True
