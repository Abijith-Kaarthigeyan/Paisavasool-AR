from uuid import UUID

from src.core.services.invoice_status_resolver import InvoiceStatusResolver
from src.data.repositories.customer_repository import CustomerRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.observability.logging.logger import logger


class CandidateSearchService:
    """Service responsible for searching candidate invoices or customers for fuzzy matching."""

    def __init__(
        self,
        invoice_repository: InvoiceRepository,
        customer_repository: CustomerRepository,
    ):
        """Initializes the candidate search service.

        Args:
            invoice_repository: The InvoiceRepository.
            customer_repository: The CustomerRepository.
        """
        self.invoice_repository = invoice_repository
        self.customer_repository = customer_repository

    async def search_candidates(
        self,
        *,
        invoice_ids_exist: bool,
        resolved_customer_id: UUID | None = None,
    ) -> dict:
        """Searches for invoice or customer candidates depending on inputs.

        Args:
            invoice_ids_exist: True if invoice IDs are present in request.
            resolved_customer_id: UUID of resolved customer if any.

        Returns:
            A dictionary with:
                "candidate_type": "INVOICE" | "CUSTOMER"
                "candidates": list[dict]
        """
        logger.info(
            "Running Candidate Search: invoice_ids_exist=%s, resolved_customer_id=%s",
            invoice_ids_exist,
            resolved_customer_id,
        )

        if invoice_ids_exist:
            # Mode 1: Invoice Candidate Search
            # Query by customer, invoice status (PENDING, PARTIALLY_PAID), outstanding_amount > 0
            if resolved_customer_id:
                invoices = await self.invoice_repository.get_open_invoices_by_customer(
                    resolved_customer_id
                )
                candidates = [
                    {
                        "invoice_id": str(inv.id),
                        "invoice_number": inv.invoice_number,
                        "customer_name": inv.customer.customer_name
                        if inv.customer
                        else "",
                    }
                    for inv in invoices
                ]
            else:
                # Fallback: if customer is not yet resolved, return all open invoices
                from sqlalchemy import select
                from sqlalchemy.orm import selectinload

                from src.data.models.postgres.invoice import Invoice

                query = (
                    select(Invoice)
                    .options(selectinload(Invoice.customer))
                    .where(
                        Invoice.status.in_(InvoiceStatusResolver.OPEN_INVOICE_STATUSES),
                        Invoice.outstanding_amount > 0,
                        Invoice.is_deleted.is_(False),
                    )
                )
                result = await self.invoice_repository.db.execute(query)
                all_open = list(result.scalars().all())
                # Ensure unique
                seen = set()
                candidates = []
                for inv in all_open:
                    if inv.id not in seen:
                        seen.add(inv.id)
                        candidates.append(
                            {
                                "invoice_id": str(inv.id),
                                "invoice_number": inv.invoice_number,
                                "customer_name": inv.customer.customer_name
                                if inv.customer
                                else "",
                            }
                        )

            return {
                "candidate_type": "INVOICE",
                "candidates": candidates,
            }

        else:
            # Mode 2: Customer Candidate Search
            # Search customers/aliases with open invoices and outstanding_amount > 0
            customers = (
                await self.customer_repository.get_customers_with_open_invoices()
            )
            candidates = [
                {
                    "customer_id": str(cust.id),
                    "customer_name": cust.customer_name,
                    "aliases": [a.alias_name for a in cust.aliases],
                }
                for cust in customers
            ]
            return {
                "candidate_type": "CUSTOMER",
                "candidates": candidates,
            }
