from uuid import UUID

from src.core.exceptions.business_exceptions import CustomerNotFoundException
from src.data.models.postgres.customer import Customer
from src.data.repositories.customer_credit_repository import CustomerCreditRepository
from src.data.repositories.customer_repository import CustomerRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.payment_repository import PaymentRepository
from src.schemas.customer import (
    CustomerCreditResponse,
    CustomerDetailResponse,
    CustomerInvoiceResponse,
    CustomerPaymentResponse,
    CustomerResponse,
)


class CustomerService:
    """Service for customer lookup and profile aggregation."""

    def __init__(
        self,
        customer_repository: CustomerRepository,
        invoice_repository: InvoiceRepository,
        payment_repository: PaymentRepository,
        credit_repository: CustomerCreditRepository,
    ):
        self.customer_repository = customer_repository
        self.invoice_repository = invoice_repository
        self.payment_repository = payment_repository
        self.credit_repository = credit_repository

    async def list_customers(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        customer_code: str | None = None,
        search: str | None = None,
        sort_by: str | None = None,
        sort_order: str | None = None,
    ) -> tuple[list[Customer], int]:
        if customer_code:
            customer = await self.customer_repository.get_by_code(customer_code)
            return ([customer], 1) if customer else ([], 0)
        return await self.customer_repository.list_all(
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
            offset=offset,
        )

    async def get_customer_details(self, customer_id: UUID) -> CustomerDetailResponse:
        customer = await self.customer_repository.get_by_id(customer_id)
        if not customer:
            raise CustomerNotFoundException(
                f"Customer with ID {customer_id} not found."
            )

        invoices, _ = await self.invoice_repository.list_invoices(
            customer_id=customer_id, limit=1000
        )
        payments = await self.payment_repository.get_payments_by_customer_id(
            customer_id
        )
        credits = await self.credit_repository.get_credits_by_customer_id(customer_id)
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
