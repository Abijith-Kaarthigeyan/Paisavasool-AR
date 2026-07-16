from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import inspect as sa_inspect

from src.api.rest.dependencies import get_invoice_amendment_service, get_invoice_service
from src.core.security.dependencies import require_roles
from src.core.services.invoice_amendment_service import InvoiceAmendmentService
from src.core.services.invoice_service import InvoiceService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.invoice import (
    InvoiceAmendRequest,
    InvoiceAmendResponse,
    InvoiceItemResponse,
    InvoiceListResponse,
    InvoiceResponse,
    InvoiceVersionDetailResponse,
    InvoiceVersionListResponse,
    InvoiceVersionSummary,
)

router = APIRouter(prefix="/invoices", tags=["Invoice Management"])


@router.get("", response_model=InvoiceListResponse)
async def list_invoices(
    customer_id: UUID | None = Query(
        None, description="Filter invoices by customer ID"
    ),
    status: str | None = Query(None, description="Filter invoices by status"),
    search: str | None = Query(
        None, description="Search by invoice number or customer name"
    ),
    limit: int = Query(100, ge=1, le=1000, description="Limit of results returned"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    invoice_service: InvoiceService = Depends(get_invoice_service),
):
    """Retrieves a paginated list of invoices, with optional customer and status filters."""
    invoices = await invoice_service.list_invoices(
        customer_id=customer_id,
        status=status,
        search=search,
        limit=limit,
        offset=offset,
    )
    return InvoiceListResponse(
        invoices=[
            _invoice_list_response(inv) for inv in invoices
        ]
    )


def _invoice_list_response(invoice) -> InvoiceResponse:
    """Serialize list rows without lazy-loading invoice.purchase_order.

    List queries only selectinload customer. Accessing the purchase_order
    relationship during Pydantic validation triggers MissingGreenlet in async.
    """
    state = sa_inspect(invoice)
    payload = {attr.key: getattr(invoice, attr.key) for attr in state.mapper.column_attrs}
    payload["customer"] = (
        None if "customer" in state.unloaded else invoice.customer
    )
    payload["purchase_order"] = None
    return InvoiceResponse.model_validate(payload)

@router.get("/{id}", response_model=InvoiceResponse)
async def get_invoice(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    invoice_service: InvoiceService = Depends(get_invoice_service),
):
    """Fetches details of a specific invoice by its ID."""
    return await invoice_service.get_invoice_detail(id)


@router.get("/{id}/items", response_model=list[InvoiceItemResponse])
async def get_invoice_items(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    invoice_service: InvoiceService = Depends(get_invoice_service),
):
    """Fetches all line items associated with a specific invoice."""
    items = await invoice_service.get_invoice_items(id)
    return [InvoiceItemResponse.model_validate(item) for item in items]


@router.post("/{id}/amend", response_model=InvoiceAmendResponse)
async def amend_invoice(
    id: UUID,
    payload: InvoiceAmendRequest,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    amendment_service: InvoiceAmendmentService = Depends(get_invoice_amendment_service),
):
    """Applies an invoice amendment, creating a version snapshot and recalculating balances."""
    result = await amendment_service.amend_from_request(
        id,
        payload.model_dump(),
        default_created_by=current_user.email,
    )
    return InvoiceAmendResponse(
        invoice_id=UUID(result["invoice_id"]),
        invoice_number=result["invoice_number"],
        version=result["version"],
        total_amount=result["total_amount"],
        outstanding_amount=result["outstanding_amount"],
        status=result["status"],
        paid_amount=result["paid_amount"],
        credit_amount=result.get("credit_amount", 0.0),
        customer_credit_id=result.get("customer_credit_id"),
    )


@router.get("/{id}/versions", response_model=InvoiceVersionListResponse)
async def list_invoice_versions(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    amendment_service: InvoiceAmendmentService = Depends(get_invoice_amendment_service),
):
    """Lists version history for an invoice."""
    versions = await amendment_service.list_versions(id)
    return InvoiceVersionListResponse(
        versions=[InvoiceVersionSummary(**v) for v in versions]
    )


@router.get("/{id}/versions/{version}", response_model=InvoiceVersionDetailResponse)
async def get_invoice_version(
    id: UUID,
    version: int,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    amendment_service: InvoiceAmendmentService = Depends(get_invoice_amendment_service),
):
    """Fetches a specific invoice version snapshot."""
    snapshot = await amendment_service.get_version_snapshot(id, version)
    return InvoiceVersionDetailResponse(**snapshot)
