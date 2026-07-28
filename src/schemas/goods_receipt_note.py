from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, computed_field

GrnStatus = Literal["LINKED", "UNLINKED", "FAILED"]


class ExtractedGrnItemSchema(BaseModel):
    description: str
    quantity: float = 1.0


class ExtractedGrnSchema(BaseModel):
    grn_number: str
    grn_date: str
    po_number: str | None = None
    notes: str | None = None
    grn_items: list[ExtractedGrnItemSchema] = Field(default_factory=list)


class GoodsReceiptNoteItemResponse(BaseModel):
    id: UUID
    grn_id: UUID
    description: str
    quantity: float
    created_at: datetime

    class Config:
        from_attributes = True


class GoodsReceiptNoteResponse(BaseModel):
    id: UUID
    grn_number: str
    grn_date: date
    po_number: str | None = None
    po_id: UUID | None = None
    notes: str | None = None
    status: GrnStatus
    batch_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    source_file_path: str | None = Field(default=None, exclude=True)
    source_file_name: str | None = None
    items: list[GoodsReceiptNoteItemResponse] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def has_source_pdf(self) -> bool:
        return self.source_file_path is not None

    class Config:
        from_attributes = True


class GoodsReceiptNoteListResponse(BaseModel):
    goods_receipt_notes: list[GoodsReceiptNoteResponse]
    total: int = 0


class LinkGrnPoRequest(BaseModel):
    po_id: UUID


class LinkGrnPoResponse(BaseModel):
    grn_id: UUID
    po_id: UUID
    linked: bool
    status: GrnStatus
