from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.exceptions.business_exceptions import ValidationException
from src.core.services.audit_service import AuditService
from src.core.services.invoice_domain_service import InvoiceDomainService
from src.core.services.invoice_status_resolver import InvoiceStatusResolver
from src.core.services.normalization_service import NormalizationService
from src.data.repositories.customer_credit_repository import CustomerCreditRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.matching_decision_repository import (
    MatchingDecisionRepository,
)
from src.data.repositories.payment_match_repository import PaymentMatchRepository
from src.data.repositories.payment_repository import PaymentRepository
from src.observability.logging.logger import logger


class SettlementService:
    """Service responsible for matching-decision resolution and final payment allocation."""

    def __init__(
        self,
        db: AsyncSession,
        payment_repository: PaymentRepository,
        invoice_repository: InvoiceRepository,
        payment_match_repository: PaymentMatchRepository,
        customer_credit_repository: CustomerCreditRepository,
        matching_decision_repository: MatchingDecisionRepository,
        invoice_domain_service: InvoiceDomainService,
        audit_service: AuditService,
    ):
        """Initializes the settlement service.

        Args:
            db: The database session.
            payment_repository: Repository for payments.
            invoice_repository: Repository for invoices.
            payment_match_repository: Repository for matches.
            customer_credit_repository: Repository for customer credits.
            matching_decision_repository: Repository for decisions.
            invoice_domain_service: Service for invoice status/amount mutations.
            audit_service: Audit logging service.
        """
        self.db = db
        self.payment_repository = payment_repository
        self.invoice_repository = invoice_repository
        self.payment_match_repository = payment_match_repository
        self.customer_credit_repository = customer_credit_repository
        self.matching_decision_repository = matching_decision_repository
        self.invoice_domain_service = invoice_domain_service
        self.audit_service = audit_service

    async def settle_payment(
        self,
        *,
        payment_id: UUID,
        resolved_customer_id: UUID | None = None,
        explicit_allocations: list[dict] | None = None,
        invoice_numbers_filter: list[str] | None = None,
        decision_status: str = "AUTO_APPROVED",
        decision_reason: str = "Automated matching resolution completed.",
        user_id: UUID | None = None,
    ) -> dict:
        """Applies a payment amount to invoices according to system matching rules.

        Executes inside a single database transaction.

        Args:
            payment_id: The UUID of the payment record.
            resolved_customer_id: The resolved customer UUID.
            explicit_allocations: Optional list of explicit allocations {"invoice_id": UUID/str, "amount": float}.
            invoice_numbers_filter: Optional list of specific invoice numbers (e.g. INV-1001) to prioritize/apply.
            decision_status: Status of match decision (AUTO_APPROVED or MANUALLY_APPROVED).
            decision_reason: Reason for matching decision.
            user_id: ID of the user performing manual approval.

        Returns:
            A dictionary summarizing settlement allocations.
        """
        logger.info(
            "Settling payment %s: resolved_customer=%s, explicit_allocations=%s, filter=%s",
            payment_id,
            resolved_customer_id,
            explicit_allocations,
            invoice_numbers_filter,
        )

        # Retrieve Payment record
        payment = await self.payment_repository.get_by_id(payment_id)
        if not payment:
            raise ValidationException(f"Payment with ID {payment_id} not found.")

        customer_id = resolved_customer_id or payment.customer_id
        if not customer_id and not explicit_allocations:
            raise ValidationException(
                "Cannot settle payment: Customer is not resolved and no allocations provided."
            )

        # We execute the allocation logic
        applied_allocations = []
        payment_amount_applied = 0.0
        remaining_payment = float(payment.payment_amount)
        today = date.today()

        # CASE 8: Explicit Allocation
        if explicit_allocations:
            logger.info("Applying explicit allocations: %s", explicit_allocations)
            for alloc in explicit_allocations:
                inv_id_raw = alloc.get("invoice_id")
                alloc_amount = float(alloc.get("amount", 0.0))

                if not inv_id_raw or alloc_amount <= 0:
                    continue

                inv_id = UUID(inv_id_raw) if isinstance(inv_id_raw, str) else inv_id_raw
                invoice = await self.invoice_repository.get_by_id(inv_id)
                if not invoice:
                    raise ValidationException(f"Invoice with ID {inv_id} not found.")

                outstanding = float(invoice.outstanding_amount)
                if alloc_amount > remaining_payment:
                    raise ValidationException(
                        f"Allocated amount {alloc_amount} exceeds remaining payment {remaining_payment}"
                    )

                # Update invoice status using domain service
                if abs(alloc_amount - outstanding) < 0.01 or alloc_amount > outstanding:
                    await self.invoice_domain_service.mark_paid(invoice.id)
                else:
                    new_outstanding = outstanding - alloc_amount
                    await self.invoice_domain_service.mark_partially_paid(
                        invoice.id, new_outstanding
                    )

                # Create PaymentMatch
                await self.payment_match_repository.create_match(
                    payment_id=payment.id,
                    invoice_id=invoice.id,
                    matched_amount=alloc_amount,
                    confidence_score=100.0,
                    match_type="MANUAL"
                    if decision_status == "MANUALLY_APPROVED"
                    else "EXACT",
                )

                remaining_payment -= alloc_amount
                payment_amount_applied += alloc_amount
                applied_allocations.append(
                    {
                        "invoice_id": str(invoice.id),
                        "invoice_number": invoice.invoice_number,
                        "allocated_amount": alloc_amount,
                    }
                )

        # Deterministic Greedy Allocation Cases
        else:
            invoices_to_allocate = []

            # If specific invoices are mentioned/filtered (Case 5, Case 7)
            if invoice_numbers_filter:
                logger.info(
                    "Retrieving open invoices matching filter: %s",
                    invoice_numbers_filter,
                )
                for num in invoice_numbers_filter:
                    normalized_num = NormalizationService.normalize_invoice_number(num)
                    inv = await self.invoice_repository.get_by_number(normalized_num)
                    if (
                        inv
                        and inv.status in InvoiceStatusResolver.OPEN_INVOICE_STATUSES
                        and inv.outstanding_amount > 0
                    ):
                        invoices_to_allocate.append(inv)
            # Default: retrieve all open invoices for customer (Case 9)
            elif customer_id:
                logger.info("Retrieving all open invoices for customer %s", customer_id)
                invoices_to_allocate = (
                    await self.invoice_repository.get_open_invoices_by_customer(
                        customer_id
                    )
                )

            # Sort Invoices:
            # 1. Overdue first (due_date < today)
            # 2. Earliest due date (due_date ASC)
            # 3. Oldest invoice date (invoice_date ASC)
            def sort_key(inv):
                is_overdue = inv.due_date < today
                # True should sort BEFORE False, so we put -1 for True and 0 for False (overdue DESC)
                overdue_part = -1 if is_overdue else 0
                return (overdue_part, inv.due_date, inv.invoice_date)

            invoices_to_allocate.sort(key=sort_key)

            # Greedily allocate funds
            for invoice in invoices_to_allocate:
                if remaining_payment <= 0:
                    break

                outstanding = float(invoice.outstanding_amount)
                if remaining_payment >= outstanding:
                    applied = outstanding
                    remaining_payment -= outstanding
                    await self.invoice_domain_service.mark_paid(invoice.id)
                else:
                    applied = remaining_payment
                    remaining_payment = 0.0
                    await self.invoice_domain_service.mark_partially_paid(
                        invoice.id, outstanding - applied
                    )

                # Create PaymentMatch
                await self.payment_match_repository.create_match(
                    payment_id=payment.id,
                    invoice_id=invoice.id,
                    matched_amount=applied,
                    confidence_score=100.0
                    if decision_status == "AUTO_APPROVED"
                    else 90.0,
                    match_type="EXACT"
                    if decision_status == "AUTO_APPROVED"
                    else "FUZZY",
                )

                payment_amount_applied += applied
                applied_allocations.append(
                    {
                        "invoice_id": str(invoice.id),
                        "invoice_number": invoice.invoice_number,
                        "allocated_amount": applied,
                    }
                )

        # Overpayment: remaining_payment > 0
        customer_credit_id = None
        if remaining_payment > 0.01 and customer_id:
            logger.info(
                "Overpayment detected. Generating credit of %.2f for customer %s",
                remaining_payment,
                customer_id,
            )
            credit = await self.customer_credit_repository.create_credit(
                customer_id=customer_id,
                payment_id=payment.id,
                credit_amount=remaining_payment,
                status="AVAILABLE",
            )
            customer_credit_id = credit.id

        # Update Payment Record
        payment.status = "SETTLED"
        if customer_id:
            payment.customer_id = customer_id
        await self.payment_repository.update_payment(payment)

        # Create Matching Decision
        decision_type = "SINGLE_INVOICE"
        if explicit_allocations:
            decision_type = "EXPLICIT_ALLOCATION"
        elif len(applied_allocations) > 1:
            decision_type = "MULTI_INVOICE"
        elif not applied_allocations:
            decision_type = "NO_INVOICE"

        await self.matching_decision_repository.create_decision(
            payment_id=payment.id,
            decision_type=decision_type,
            confidence=100.0 if decision_status == "AUTO_APPROVED" else 90.0,
            decision_reason=decision_reason,
            decision_status=decision_status,
            created_by=user_id,
        )

        # Record Audit Logs
        await self.audit_service.log_event(
            action="SETTLEMENT_COMPLETED",
            entity_type="Payment",
            entity_id=payment.id,
            user_id=user_id or payment.payment_upload.uploaded_by,
            metadata={
                "allocated_amount": payment_amount_applied,
                "credit_amount": remaining_payment,
                "allocations": applied_allocations,
            },
        )

        return {
            "payment_id": str(payment.id),
            "status": "SETTLED",
            "allocated_amount": payment_amount_applied,
            "credit_amount": remaining_payment,
            "customer_credit_id": str(customer_credit_id)
            if customer_credit_id
            else None,
            "allocations": applied_allocations,
        }
