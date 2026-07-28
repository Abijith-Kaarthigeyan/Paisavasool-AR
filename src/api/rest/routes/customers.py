from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from src.api.rest.dependencies import get_customer_service
from src.core.security.dependencies import require_roles
from src.core.services.customer_service import CustomerService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.customer import CustomerDetailResponse, CustomerResponse

router = APIRouter(prefix="/customers", tags=["Customer Management"])


@router.get("", response_model=list[CustomerResponse])
async def list_customers(
    response: Response,
    limit: int = Query(100, ge=1, le=1000, description="Limit of results returned"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    customer_code: str | None = Query(None, description="Filter by customer code"),
    search: str | None = Query(
        None, description="Search by customer name, code, or email"
    ),
    sort_by: str | None = Query(
        None,
        description="Allowlisted sort column: customer_name, customer_code, created_at",
    ),
    sort_order: str | None = Query(
        None, description="Sort direction: asc or desc (default asc)"
    ),
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    customer_service: CustomerService = Depends(get_customer_service),
):
    """Retrieves a list of all active customers."""
    customers, total = await customer_service.list_customers(
        limit=limit,
        offset=offset,
        customer_code=customer_code,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    response.headers["X-Total-Count"] = str(total)
    return [CustomerResponse.model_validate(cust) for cust in customers]


@router.get("/{id}", response_model=CustomerDetailResponse)
async def get_customer_details(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    customer_service: CustomerService = Depends(get_customer_service),
):
    """Fetches full profile, aliases, and transaction history (invoices, payments, credits) of a customer."""
    return await customer_service.get_customer_details(id)
