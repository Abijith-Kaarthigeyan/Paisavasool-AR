from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.rest.dependencies import (
    get_customer_credit_repository,
    get_customer_repository,
)
from src.core.security.dependencies import require_roles
from src.data.clients.postgres_client import get_async_db
from src.data.repositories.customer_credit_repository import (
    CustomerCreditRepository,
)
from src.data.repositories.customer_repository import CustomerRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.payment_repository import PaymentRepository
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.customer import (
    CustomerCreditResponse,
    CustomerDetailResponse,
    CustomerInvoiceResponse,
    CustomerPaymentResponse,
    CustomerResponse,
)

router = APIRouter(prefix="/customers", tags=["Customer Management"])


@router.get("", response_model=list[CustomerResponse])
async def list_customers(
    limit: int = Query(100, ge=1, le=1000, description="Limit of results returned"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    customer_code: str | None = Query(None, description="Filter by customer code"),
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    db: AsyncSession = Depends(get_async_db),
    customer_repo: CustomerRepository = Depends(get_customer_repository),
):
    """Retrieves a list of all active customers."""
    if customer_code:
        customer = await customer_repo.get_by_code(customer_code)
        if not customer:
            return []
        return [CustomerResponse.model_validate(customer)]
    customers = await customer_repo.list_all(limit=limit, offset=offset)
    return [CustomerResponse.model_validate(cust) for cust in customers]


@router.get("/{id}", response_model=CustomerDetailResponse)
async def get_customer_details(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    db: AsyncSession = Depends(get_async_db),
    customer_repo: CustomerRepository = Depends(get_customer_repository),
    credit_repo: CustomerCreditRepository = Depends(get_customer_credit_repository),
):
    """Fetches full profile, aliases, and transaction history (invoices, payments, credits) of a customer."""
    customer = await customer_repo.get_by_id(id)
    if not customer:
        raise HTTPException(status_code=404, detail=f"Customer with ID {id} not found.")

    invoice_repo = InvoiceRepository(db)
    payment_repo = PaymentRepository(db)

    invoices = await invoice_repo.list_invoices(customer_id=id, limit=1000)
    payments = await payment_repo.get_payments_by_customer_id(id)
    credits = await credit_repo.get_credits_by_customer_id(id)

    aliases = (
        [alias.alias_name for alias in customer.aliases] if customer.aliases else []
    )

    return CustomerDetailResponse(
        customer=CustomerResponse.model_validate(customer),
        aliases=aliases,
        invoices=[CustomerInvoiceResponse.model_validate(inv) for inv in invoices],
        payments=[CustomerPaymentResponse.model_validate(pmt) for pmt in payments],
        credits=[CustomerCreditResponse.model_validate(crd) for crd in credits],
    )
