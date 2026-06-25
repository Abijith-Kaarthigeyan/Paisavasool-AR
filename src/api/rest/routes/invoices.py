from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.rest.collections_dependencies import (
    get_audit_service,
    get_collection_activity_service,
    get_collection_case_repository,
    get_collection_case_service,
)
from src.core.exceptions.business_exceptions import InvoiceNotFoundException
from src.core.security.dependencies import require_roles
from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.invoice_amendment_service import InvoiceAmendmentService
from src.data.clients.postgres_client import get_async_db
from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.customer_credit_repository import CustomerCreditRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.invoice_version_repository import InvoiceVersionRepository
from src.data.repositories.payment_match_repository import PaymentMatchRepository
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


def get_invoice_amendment_service(
    db: AsyncSession = Depends(get_async_db),
    case_repo: CollectionCaseRepository = Depends(get_collection_case_repository),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
    activity_service: CollectionActivityService = Depends(
        get_collection_activity_service
    ),
    audit_service: AuditService = Depends(get_audit_service),
) -> InvoiceAmendmentService:
    return InvoiceAmendmentService(
        invoice_repository=InvoiceRepository(db),
        invoice_version_repository=InvoiceVersionRepository(db),
        payment_match_repository=PaymentMatchRepository(db),
        collection_case_repository=case_repo,
        collection_case_service=case_service,
        collection_activity_service=activity_service,
        aging_snapshot_repository=AgingSnapshotRepository(db),
        customer_credit_repository=CustomerCreditRepository(db),
        audit_service=audit_service,
    )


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
    invoice = await invoice_repo.get_by_id(id)
    if not invoice:
        raise InvoiceNotFoundException(f"Invoice with ID {id} not found.")
    items = await invoice_repo.get_invoice_items(id)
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
    amendment_dict = payload.model_dump()
    items = amendment_dict.pop("items", [])
    meta = {
        "change_reason": amendment_dict.pop("change_reason", None),
        "change_source": amendment_dict.pop("change_source", "DISPUTE_AMENDMENT"),
        "dispute_id": amendment_dict.pop("dispute_id", None),
        "recommendation_id": amendment_dict.pop("recommendation_id", None),
        "created_by": amendment_dict.pop("created_by", current_user.email),
    }
    amendment_dict["items"] = list(items)
    result = await amendment_service.amend_invoice(
        id,
        amendment_payload=amendment_dict,
        **meta,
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
