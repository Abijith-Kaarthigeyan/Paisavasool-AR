from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from src.api.rest.dependencies import (
    get_grn_service,
    get_po_link_service,
    get_purchase_order_service,
)
from src.api.rest.routes.invoices import _invoice_list_response
from src.core.security.dependencies import require_roles
from src.core.services.grn_service import GrnService
from src.core.services.po_link_service import PoLinkService
from src.core.services.purchase_order_service import PurchaseOrderService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.goods_receipt_note import (
    GoodsReceiptNoteListResponse,
    GoodsReceiptNoteResponse,
)
from src.schemas.invoice import InvoiceListResponse
from src.schemas.purchase_order import (
    LinkInvoiceRequest,
    LinkInvoiceResponse,
    PurchaseOrderItemResponse,
    PurchaseOrderListResponse,
    PurchaseOrderResponse,
)

router = APIRouter(prefix="/purchase-orders", tags=["Purchase Order Management"])


@router.get("", response_model=PurchaseOrderListResponse)
async def list_purchase_orders(
    customer_id: UUID | None = Query(
        None, description="Filter purchase orders by customer ID"
    ),
    status: str | None = Query(None, description="Filter purchase orders by status"),
    search: str | None = Query(
        None, description="Search by PO number or customer name"
    ),
    po_date_from: date | None = Query(None, description="PO date range start"),
    po_date_to: date | None = Query(None, description="PO date range end"),
    total_amount_min: float | None = Query(None, description="Minimum total amount"),
    total_amount_max: float | None = Query(None, description="Maximum total amount"),
    sort_by: str | None = Query(
        None,
        description=(
            "Allowlisted sort column: po_number, po_date, requested_delivery_date, "
            "total_amount, status, created_at"
        ),
    ),
    sort_order: str | None = Query(
        "desc", description="Sort direction: asc or desc (default desc)"
    ),
    limit: int = Query(100, ge=1, le=1000, description="Limit of results returned"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    purchase_order_service: PurchaseOrderService = Depends(get_purchase_order_service),
):
    """Retrieves a paginated list of purchase orders with optional filters."""
    purchase_orders, total = await purchase_order_service.list_purchase_orders(
        customer_id=customer_id,
        status=status,
        search=search,
        po_date_from=po_date_from,
        po_date_to=po_date_to,
        total_amount_min=total_amount_min,
        total_amount_max=total_amount_max,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )
    po_ids = [po.id for po in purchase_orders]
    linked_counts = await purchase_order_service.get_linked_invoice_counts(po_ids)
    linked_grn_counts = await purchase_order_service.get_linked_grn_counts(po_ids)
    return PurchaseOrderListResponse(
        purchase_orders=[
            PurchaseOrderResponse.model_validate(po).model_copy(
                update={
                    "linked_invoice_count": linked_counts.get(po.id, 0),
                    "linked_grn_count": linked_grn_counts.get(po.id, 0),
                }
            )
            for po in purchase_orders
        ],
        total=total,
    )


@router.get("/{id}", response_model=PurchaseOrderResponse)
async def get_purchase_order(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    purchase_order_service: PurchaseOrderService = Depends(get_purchase_order_service),
):
    """Fetches details of a specific purchase order by its ID."""
    purchase_order = await purchase_order_service.get_purchase_order(id)
    return PurchaseOrderResponse.model_validate(purchase_order)


@router.get("/{id}/items", response_model=list[PurchaseOrderItemResponse])
async def get_purchase_order_items(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    purchase_order_service: PurchaseOrderService = Depends(get_purchase_order_service),
):
    """Fetches all line items associated with a specific purchase order."""
    items = await purchase_order_service.get_purchase_order_items(id)
    return [PurchaseOrderItemResponse.model_validate(item) for item in items]


@router.get("/{id}/source-pdf")
async def get_purchase_order_source_pdf(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    purchase_order_service: PurchaseOrderService = Depends(get_purchase_order_service),
):
    """Streams the original uploaded PO PDF inline for browser preview."""
    content, filename = await purchase_order_service.get_source_pdf(id)
    safe_name = filename.replace('"', "")
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
    )


@router.get("/{id}/invoices", response_model=InvoiceListResponse)
async def get_purchase_order_invoices(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    purchase_order_service: PurchaseOrderService = Depends(get_purchase_order_service),
):
    """Lists invoices linked to a specific purchase order."""
    invoices = await purchase_order_service.get_linked_invoices(id)
    return InvoiceListResponse(
        invoices=[_invoice_list_response(inv) for inv in invoices]
    )


@router.get("/{id}/grns", response_model=GoodsReceiptNoteListResponse)
async def get_purchase_order_grns(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    grn_service: GrnService = Depends(get_grn_service),
):
    """Lists goods receipt notes linked to a specific purchase order."""
    grns = await grn_service.list_by_po_id(id)
    return GoodsReceiptNoteListResponse(
        goods_receipt_notes=[
            GoodsReceiptNoteResponse.model_validate(grn) for grn in grns
        ]
    )


@router.post("/{id}/link-invoice", response_model=LinkInvoiceResponse)
async def link_invoice_to_purchase_order(
    id: UUID,
    payload: LinkInvoiceRequest,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    po_link_service: PoLinkService = Depends(get_po_link_service),
):
    """Manually links an invoice to a purchase order with customer/PO guardrails."""
    result = await po_link_service.manual_link_invoice(
        po_id=id,
        invoice_id=payload.invoice_id,
    )
    return LinkInvoiceResponse(**result)
