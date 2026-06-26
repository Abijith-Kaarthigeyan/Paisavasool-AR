from src.core.services.invoice_status_resolver import InvoiceStatusResolver
from src.core.services.normalization_service import NormalizationService
from src.data.repositories.customer_alias_repository import CustomerAliasRepository
from src.data.repositories.customer_repository import CustomerRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.observability.logging.logger import logger


class MatchingService:
    """Service responsible for deterministic exact matching of invoices and customers."""

    def __init__(
        self,
        invoice_repository: InvoiceRepository,
        customer_repository: CustomerRepository,
        customer_alias_repository: CustomerAliasRepository,
    ):
        """Initializes matching service.

        Args:
            invoice_repository: Repository for Invoices.
            customer_repository: Repository for Customers.
            customer_alias_repository: Repository for CustomerAliases.
        """
        self.invoice_repository = invoice_repository
        self.customer_repository = customer_repository
        self.customer_alias_repository = customer_alias_repository

    async def find_exact_matches(
        self,
        *,
        customer_name: str | None,
        invoice_ids: list[str],
    ) -> dict:
        """Attempts to find exact matches for invoices and resolved customer.

        Args:
            customer_name: Original extracted customer name.
            invoice_ids: Extracted invoice number codes.

        Returns:
            A dict with keys:
                "status": "MATCH_FOUND" | "MATCH_NOT_FOUND"
                "matched_customer_id": UUID or None
                "matched_invoice_ids": List of exact matched invoice UUIDs (str format)
        """
        logger.info(
            "Running Matching Service with customer_name=%s, invoice_ids=%s",
            customer_name,
            invoice_ids,
        )

        if not invoice_ids:
            logger.info("No invoice IDs provided. Direct matching skipped.")
            return {
                "status": "MATCH_NOT_FOUND",
                "matched_customer_id": None,
                "matched_invoice_ids": [],
            }

        # 1. Resolve customer first
        resolved_customer = None
        if customer_name:
            normalized_name = NormalizationService.normalize_customer_name(
                customer_name
            )
            if normalized_name:
                # Try customer lookup by name
                resolved_customer = await self.customer_repository.get_by_name(
                    normalized_name
                )
                if not resolved_customer:
                    # Try alias lookup
                    resolved_customer = (
                        await self.customer_alias_repository.get_by_alias(
                            normalized_name
                        )
                    )

        # Fallback: resolve customer from the first invoice if customer_name is missing/empty
        if not resolved_customer and invoice_ids:
            first_inv_num = NormalizationService.normalize_invoice_number(
                invoice_ids[0]
            )
            first_invoice = await self.invoice_repository.get_by_number(first_inv_num)
            if first_invoice:
                resolved_customer = await self.customer_repository.get_by_id(
                    first_invoice.customer_id
                )

        if not resolved_customer:
            logger.info("Could not resolve customer exactly. Direct matching skipped.")
            return {
                "status": "MATCH_NOT_FOUND",
                "matched_customer_id": None,
                "matched_invoice_ids": [],
            }

        # 2. Look up all invoices and match against customer and status PENDING / PARTIALLY_PAID
        matched_invoice_ids = []
        for raw_inv_id in invoice_ids:
            normalized_inv_num = NormalizationService.normalize_invoice_number(
                raw_inv_id
            )
            invoice = await self.invoice_repository.get_by_number(normalized_inv_num)
            if not invoice:
                logger.info("Invoice %s not found in database.", normalized_inv_num)
                return {
                    "status": "MATCH_NOT_FOUND",
                    "matched_customer_id": resolved_customer.id,
                    "matched_invoice_ids": [],
                }

            # Verify customer ownership and status
            if invoice.customer_id != resolved_customer.id:
                logger.info(
                    "Invoice %s belongs to customer %s, not resolved customer %s",
                    invoice.invoice_number,
                    invoice.customer_id,
                    resolved_customer.id,
                )
                return {
                    "status": "MATCH_NOT_FOUND",
                    "matched_customer_id": resolved_customer.id,
                    "matched_invoice_ids": [],
                }

            if invoice.status not in InvoiceStatusResolver.OPEN_INVOICE_STATUSES:
                logger.info(
                    "Invoice %s has status %s, not an open invoice status",
                    invoice.invoice_number,
                    invoice.status,
                )
                return {
                    "status": "MATCH_NOT_FOUND",
                    "matched_customer_id": resolved_customer.id,
                    "matched_invoice_ids": [],
                }

            matched_invoice_ids.append(str(invoice.id))

        logger.info(
            "Exact deterministic match found for all invoices: %s", matched_invoice_ids
        )
        return {
            "status": "MATCH_FOUND",
            "matched_customer_id": resolved_customer.id,
            "matched_invoice_ids": matched_invoice_ids,
        }
