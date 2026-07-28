from uuid import UUID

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
        self.invoice_repository = invoice_repository
        self.customer_repository = customer_repository

    async def search_candidates(
        self,
        *,
        invoice_ids_exist: bool,
        resolved_customer_id: UUID | None = None,
    ) -> dict:
        """Searches for invoice or customer candidates depending on inputs."""
        logger.info(
            "Running Candidate Search: invoice_ids_exist=%s, resolved_customer_id=%s",
            invoice_ids_exist,
            resolved_customer_id,
        )

        if invoice_ids_exist:
            if resolved_customer_id:
                invoices = await self.invoice_repository.get_open_invoices_by_customer(
                    resolved_customer_id
                )
            else:
                invoices = await self.invoice_repository.list_all_open_invoices()

            seen: set[UUID] = set()
            candidates = []
            for inv in invoices:
                if inv.id in seen:
                    continue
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

        customers = await self.customer_repository.get_customers_with_open_invoices()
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
