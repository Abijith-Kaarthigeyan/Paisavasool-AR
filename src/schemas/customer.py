from datetime import datetime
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
