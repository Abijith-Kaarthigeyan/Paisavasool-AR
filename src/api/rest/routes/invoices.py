from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.exceptions.business_exceptions import InvoiceNotFoundException
from src.core.security.dependencies import require_roles
from src.data.clients.postgres_client import get_async_db
from src.data.repositories.invoice_repository import InvoiceRepository
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.invoice import (
    InvoiceItemResponse,
    InvoiceListResponse,
    InvoiceResponse,
)

router = APIRouter(prefix="/invoices", tags=["Invoice Management"])


@router.get("", response_model=InvoiceListResponse)
async def list_invoices(
    customer_id: UUID | None = Query(
        None, description="Filter invoices by customer ID"
    ),
    status: str | None = Query(None, description="Filter invoices by status"),
    limit: int = Query(100, ge=1, le=1000, description="Limit of results returned"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    db: AsyncSession = Depends(get_async_db),
):
    """Retrieves a paginated list of invoices, with optional customer and status filters."""
    invoice_repo = InvoiceRepository(db)
    invoices = await invoice_repo.list_invoices(
        customer_id=customer_id,
        status=status,
        limit=limit,
        offset=offset,
    )
    return InvoiceListResponse(
        invoices=[InvoiceResponse.model_validate(inv) for inv in invoices]
    )


@router.get("/{id}", response_model=InvoiceResponse)
async def get_invoice(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    db: AsyncSession = Depends(get_async_db),
):
    """Fetches details of a specific invoice by its ID."""
    invoice_repo = InvoiceRepository(db)
    invoice = await invoice_repo.get_by_id(id)
    if not invoice:
        raise InvoiceNotFoundException(f"Invoice with ID {id} not found.")
    return invoice


@router.get("/{id}/items", response_model=list[InvoiceItemResponse])
async def get_invoice_items(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    db: AsyncSession = Depends(get_async_db),
):
    """Fetches all line items associated with a specific invoice."""
    invoice_repo = InvoiceRepository(db)
    # Check if invoice exists first
    invoice = await invoice_repo.get_by_id(id)
    if not invoice:
        raise InvoiceNotFoundException(f"Invoice with ID {id} not found.")
    items = await invoice_repo.get_invoice_items(id)
    return [InvoiceItemResponse.model_validate(item) for item in items]
