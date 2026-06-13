from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.control.agents.orchestrator_agent import (
    PaymentMatchingState,
    PaymentMatchingWorkflow,
)
from src.core.services.audit_service import AuditService
from src.core.services.auto_approval_service import AutoApprovalService
from src.core.services.candidate_search_service import CandidateSearchService
from src.core.services.confidence_service import ConfidenceService
from src.core.services.fuzzy_matching_service import FuzzyMatchingService
from src.core.services.invoice_domain_service import InvoiceDomainService
from src.core.services.matching_service import MatchingService
from src.core.services.payment_creation_service import PaymentCreationService
from src.core.services.review_service import PaymentReviewService
from src.core.services.settlement_service import SettlementService
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.customer_alias_repository import CustomerAliasRepository
from src.data.repositories.customer_credit_repository import CustomerCreditRepository
from src.data.repositories.customer_repository import CustomerRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.matching_decision_repository import (
    MatchingDecisionRepository,
)
from src.data.repositories.payment_match_repository import PaymentMatchRepository
from src.data.repositories.payment_repository import PaymentRepository
from src.data.repositories.payment_review_queue_repository import (
    PaymentReviewQueueRepository,
)
from src.data.repositories.payment_upload_repository import PaymentUploadRepository
from src.observability.logging.logger import logger


class PaymentMatchingTriggerService:
    """Service responsible for triggering the downstream Payment Matching agentic workflow."""

    async def trigger_matching_workflow(
        self,
        *,
        payment_upload_id: UUID,
        raw_text: str,
        db: AsyncSession,
    ) -> None:
        """Triggers the payment matching workflow with the extracted raw text.

        Args:
            payment_upload_id: The UUID of the payment upload.
            raw_text: The extracted raw text from the payment PDF.
            db: The async database session.

        Raises:
            Exception: If triggering the workflow fails.
        """
        logger.info(
            "Invoking Payment Matching Workflow for upload ID: %s. Raw text length: %d",
            payment_upload_id,
            len(raw_text),
        )

        # Initialize Repositories
        payment_upload_repo = PaymentUploadRepository(db)
        payment_repo = PaymentRepository(db)
        payment_match_repo = PaymentMatchRepository(db)
        customer_credit_repo = CustomerCreditRepository(db)
        matching_decision_repo = MatchingDecisionRepository(db)
        customer_repo = CustomerRepository(db)
        customer_alias_repo = CustomerAliasRepository(db)
        invoice_repo = InvoiceRepository(db)
        payment_review_repo = PaymentReviewQueueRepository(db)
        audit_repo = AuditRepository(db)

        # Initialize Services
        payment_creation_service = PaymentCreationService(payment_repo)
        matching_service = MatchingService(
            invoice_repo, customer_repo, customer_alias_repo
        )
        candidate_search_service = CandidateSearchService(invoice_repo, customer_repo)
        fuzzy_matching_service = FuzzyMatchingService()
        confidence_service = ConfidenceService()
        auto_approval_service = AutoApprovalService(matching_decision_repo)
        invoice_domain_service = InvoiceDomainService(invoice_repo)
        audit_service = AuditService(audit_repo)
        settlement_service = SettlementService(
            db=db,
            payment_repository=payment_repo,
            invoice_repository=invoice_repo,
            payment_match_repository=payment_match_repo,
            customer_credit_repository=customer_credit_repo,
            matching_decision_repository=matching_decision_repo,
            invoice_domain_service=invoice_domain_service,
            audit_service=audit_service,
        )
        review_service = PaymentReviewService(
            payment_review_repository=payment_review_repo,
            payment_repository=payment_repo,
            payment_upload_repository=payment_upload_repo,
            settlement_service=settlement_service,
            audit_service=audit_service,
        )

        # Compile Workflow
        workflow = PaymentMatchingWorkflow(
            payment_upload_repository=payment_upload_repo,
            payment_creation_service=payment_creation_service,
            matching_service=matching_service,
            candidate_search_service=candidate_search_service,
            fuzzy_matching_service=fuzzy_matching_service,
            confidence_service=confidence_service,
            auto_approval_service=auto_approval_service,
            review_service=review_service,
            settlement_service=settlement_service,
        )

        # Initialize State and Execute Graph
        initial_state = PaymentMatchingState(
            payment_upload_id=payment_upload_id,
            raw_text=raw_text,
        )

        logger.info("Executing StateGraph compilation run...")
        final_state_dict = await workflow.graph.ainvoke(initial_state.model_dump())
        final_state = PaymentMatchingState(**final_state_dict)

        if final_state.payment_status == "FAILED" and final_state.error_message:
            logger.error("Workflow failed: %s", final_state.error_message)
            raise Exception(
                f"Payment matching workflow failed: {final_state.error_message}"
            )

        logger.info(
            "Workflow finished successfully. Status: %s. Payment ID: %s",
            final_state.payment_status,
            final_state.payment_id,
        )
