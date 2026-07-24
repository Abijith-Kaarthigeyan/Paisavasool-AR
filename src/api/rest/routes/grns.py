from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from src.api.rest.dependencies import get_grn_link_service, get_grn_service
from src.core.security.dependencies import require_roles
from src.core.services.grn_link_service import GrnLinkService
from src.core.services.grn_service import GrnService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.goods_receipt_note import (
    GoodsReceiptNoteListResponse,
    GoodsReceiptNoteResponse,
    LinkGrnPoRequest,
    LinkGrnPoResponse,
)

router = APIRouter(prefix="/grns", tags=["Goods Receipt Notes"])

_READ_ROLES = [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]


@router.get("", response_model=GoodsReceiptNoteListResponse)
async def list_grns(
    status: str | None = Query(None, description="Filter by GRN status"),
    search: str | None = Query(
        None, description="Search by GRN number or PO number"
    ),
    grn_date_from: date | None = Query(None, description="GRN date range start"),
    grn_date_to: date | None = Query(None, description="GRN date range end"),
    sort_by: str | None = Query(
        None,
        description=(
            "Allowlisted sort column: grn_number, grn_date, po_number, status, "
            "created_at"
        ),
    ),
    sort_order: str | None = Query(
        "desc", description="Sort direction: asc or desc (default desc)"
    ),
    limit: int = Query(100, ge=1, le=1000, description="Limit of results returned"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    current_user: TokenPayload = Depends(require_roles(_READ_ROLES)),
    grn_service: GrnService = Depends(get_grn_service),
):
    """Retrieves a paginated list of goods receipt notes with optional filters."""
    grns, total = await grn_service.list_grns(
        status=status,
        search=search,
        grn_date_from=grn_date_from,
        grn_date_to=grn_date_to,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )
    return GoodsReceiptNoteListResponse(
        goods_receipt_notes=[
            GoodsReceiptNoteResponse.model_validate(grn) for grn in grns
        ],
        total=total,
    )


@router.get("/{id}", response_model=GoodsReceiptNoteResponse)
async def get_grn(
    id: UUID,
    current_user: TokenPayload = Depends(require_roles(_READ_ROLES)),
    grn_service: GrnService = Depends(get_grn_service),
):
    """Fetches details of a specific goods receipt note by its ID."""
    grn = await grn_service.get_grn(id)
    return GoodsReceiptNoteResponse.model_validate(grn)


@router.get("/{id}/source-pdf")
async def get_grn_source_pdf(
    id: UUID,
    current_user: TokenPayload = Depends(require_roles(_READ_ROLES)),
    grn_service: GrnService = Depends(get_grn_service),
):
    """Streams the original uploaded GRN PDF inline for browser preview."""
    content, filename = await grn_service.get_source_pdf(id)
    safe_name = filename.replace('"', "")
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
    )


@router.post("/{id}/link-po", response_model=LinkGrnPoResponse)
async def link_grn_to_purchase_order(
    id: UUID,
    payload: LinkGrnPoRequest,
    current_user: TokenPayload = Depends(require_roles(_READ_ROLES)),
    grn_link_service: GrnLinkService = Depends(get_grn_link_service),
):
    """Manually links a GRN to a purchase order when auto-match failed."""
    result = await grn_link_service.manual_link_grn(grn_id=id, po_id=payload.po_id)
    return LinkGrnPoResponse(**result)

