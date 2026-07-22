import pathlib
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from langgraph.graph import END, StateGraph
from pydantic import BaseModel, ConfigDict, Field

from src.config.settings import settings
from src.core.llm.groq_keys import iter_groq_api_keys
from src.core.exceptions.business_exceptions import ValidationException
from src.core.services.auto_approval_service import AutoApprovalService
from src.core.services.candidate_search_service import CandidateSearchService
from src.core.services.confidence_service import ConfidenceService
from src.core.services.fuzzy_matching_service import FuzzyMatchingService
from src.core.services.matching_service import MatchingService
from src.core.services.normalization_service import NormalizationService
from src.core.services.payment_creation_service import PaymentCreationService
from src.core.services.review_service import PaymentReviewService
from src.core.services.settlement_service import SettlementService
from src.core.services.validation_service import ValidationService
from src.data.repositories.payment_upload_repository import PaymentUploadRepository
from src.observability.logging.logger import logger

PROMPTS_DIR = pathlib.Path(__file__).parent / "prompts"


def load_prompt(filename: str) -> str:
    """Loads a prompt template from the prompts subdirectory."""
    with open(PROMPTS_DIR / filename, encoding="utf-8") as f:
        return f.read()


class PaymentMatchingState(BaseModel):
    """Pydantic model representing the state of the payment matching workflow."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    payment_upload_id: UUID
    payment_id: UUID | None = None
    payment_reference: str | None = None
    raw_text: str
    case_type: str | None = None
    customer_name: str | None = None
    payment_amount: Decimal | None = None
    invoice_ids: list[str] = []
    allocations: list[dict] = []
    candidates: list[dict] = []
    matched_customer_id: UUID | None = None
    matched_invoice_ids: list[str] = []
    confidence: float | None = None
    review_required: bool = False
    decision_type: str | None = None
    review_id: UUID | None = None
    settlement_result: dict | None = None
    payment_status: str = "PROCESSING"
    error_message: str | None = None


class ExtractionOutput(BaseModel):
    """Structured output expected from LLM extraction node."""

    case_type: Literal[
        "SINGLE_INVOICE", "MULTI_INVOICE", "EXPLICIT_ALLOCATION", "NO_INVOICE"
    ] = Field(description="The workflow case type based on customer instructions.")
    customer_name: str = Field(
        default="", description="Original name of customer who made the payment."
    )
    payment_amount: float = Field(
        description="Total payment transaction amount. Must be greater than 0."
    )
    payment_reference: str | None = Field(
        default=None,
        description="Any transaction ID, reference number, check number, receipt number or payment reference mentioned in the payment document.",
    )
    invoice_ids: list[str] = Field(
        default=[],
        description="List of raw invoice IDs mentioned (e.g. INV-1001, inv1002).",
    )
    allocation_provided: bool = Field(
        description="True if individual allocation amounts were explicitly provided."
    )
    allocations: list[dict] = Field(
        default=[],
        description="List of allocations containing 'invoice_id' and 'amount' keys.",
    )


class PaymentMatchingWorkflow:
    """Orchestrator class for compiled LangGraph agent workflow."""

    def __init__(
        self,
        payment_upload_repository: PaymentUploadRepository,
        payment_creation_service: PaymentCreationService,
        matching_service: MatchingService,
        candidate_search_service: CandidateSearchService,
        fuzzy_matching_service: FuzzyMatchingService,
        confidence_service: ConfidenceService,
        auto_approval_service: AutoApprovalService,
        review_service: PaymentReviewService,
        settlement_service: SettlementService,
    ):
        """Initializes the workflow with dependencies."""
        self.payment_upload_repository = payment_upload_repository
        self.payment_creation_service = payment_creation_service
        self.matching_service = matching_service
        self.candidate_search_service = candidate_search_service
        self.fuzzy_matching_service = fuzzy_matching_service
        self.confidence_service = confidence_service
        self.auto_approval_service = auto_approval_service
        self.review_service = review_service
        self.settlement_service = settlement_service

        # Build Graph
        self.graph = self._build_graph()

    def _build_graph(self) -> StateGraph:
        """Constructs and compiles the StateGraph workflow."""
        builder = StateGraph(PaymentMatchingState)

        # Register nodes
        builder.add_node("orchestrator", self.orchestrator_node)
        builder.add_node("normalization", self.normalization_node)
        builder.add_node("validation", self.validation_node)
        builder.add_node("payment_creation", self.payment_creation_node)
        builder.add_node("matching", self.matching_node)
        builder.add_node("candidate_search", self.candidate_search_node)
        builder.add_node("fuzzy_matching", self.fuzzy_matching_node)
        builder.add_node("confidence", self.confidence_node)
        builder.add_node("settlement", self.settlement_node)
        builder.add_node("review", self.review_node)
        builder.add_node("reject", self.reject_node)

        # Setup entry point
        builder.set_entry_point("orchestrator")

        # Define connections
        builder.add_edge("orchestrator", "normalization")
        builder.add_edge("normalization", "validation")

        # Conditional route from validation
        builder.add_conditional_edges(
            "validation",
            self.route_after_validation,
            {
                "valid": "payment_creation",
                "invalid": END,
            },
        )

        builder.add_edge("payment_creation", "matching")

        # Conditional route from matching
        builder.add_conditional_edges(
            "matching",
            self.route_after_matching,
            {
                "settle": "settlement",
                "search": "candidate_search",
            },
        )

        builder.add_edge("candidate_search", "fuzzy_matching")
        builder.add_edge("fuzzy_matching", "confidence")

        # Conditional route from confidence evaluation
        builder.add_conditional_edges(
            "confidence",
            self.route_after_confidence,
            {
                "settle": "settlement",
                "review": "review",
                "reject": "reject",
            },
        )

        builder.add_edge("settlement", END)
        builder.add_edge("review", END)
        builder.add_edge("reject", END)

        return builder.compile()

    # --- Node Implementations ---

    async def _invoke_extraction_llm(self, prompt: str) -> ExtractionOutput:
        """Tries OpenRouter models first, then direct Gemini, then Groq (primary key, then Groq API 2 key)."""
        openrouter_key = settings.OPENROUTER_API_KEY
        direct_gemini_key = settings.GEMINI_API_KEY

        if (
            openrouter_key
            and not openrouter_key.startswith("mock-")
            and openrouter_key.strip() != ""
        ):
            models_to_try = [
                "google/gemini-2.5-flash",
                "deepseek/deepseek-chat",
                "qwen/qwen-2.5-72b-instruct",
            ]
            for model in models_to_try:
                try:
                    logger.info(
                        "Attempting payment extraction with OpenRouter model: %s",
                        model,
                    )
                    llm = ChatOpenAI(
                        openai_api_base="https://openrouter.ai/api/v1",
                        openai_api_key=openrouter_key.strip(),
                        model=model,
                        temperature=0.0,
                    ).with_structured_output(ExtractionOutput)
                    extraction = await llm.ainvoke(prompt)
                    logger.info(
                        "OpenRouter payment extraction succeeded with model: %s",
                        model,
                    )
                    return extraction
                except Exception as e:
                    logger.warning(
                        "OpenRouter payment extraction failed with model %s: %s",
                        model,
                        str(e),
                    )

        if (
            direct_gemini_key
            and not direct_gemini_key.startswith("mock-")
            and direct_gemini_key.strip() != ""
        ):
            try:
                logger.info(
                    "Attempting direct Gemini API fallback for payment extraction with model: %s",
                    settings.GEMINI_MODEL_NAME,
                )
                llm = ChatGoogleGenerativeAI(
                    google_api_key=direct_gemini_key.strip(),
                    model=settings.GEMINI_MODEL_NAME,
                    temperature=0.0,
                ).with_structured_output(ExtractionOutput)
                extraction = await llm.ainvoke(prompt)
                logger.info("Direct Gemini payment extraction succeeded.")
                return extraction
            except Exception as e:
                logger.error("Direct Gemini payment extraction failed: %s", str(e))

        for groq_label, groq_key in iter_groq_api_keys():
            try:
                logger.info(
                    "Attempting %s fallback for payment extraction with model: %s",
                    groq_label,
                    settings.GROQ_MODEL_NAME,
                )
                llm = ChatOpenAI(
                    openai_api_base="https://api.groq.com/openai/v1",
                    openai_api_key=groq_key,
                    model=settings.GROQ_MODEL_NAME,
                    temperature=0.0,
                ).with_structured_output(
                    ExtractionOutput, method="function_calling"
                )
                extraction = await llm.ainvoke(prompt)
                logger.info("%s payment extraction succeeded.", groq_label)
                return extraction
            except Exception as e:
                logger.error("%s payment extraction failed: %s", groq_label, str(e))

        raise ValueError("All LLM extraction options failed or keys are missing/mock.")

    async def orchestrator_node(self, state: PaymentMatchingState) -> dict:
        """Invokes LLM to extract structural values from text."""
        logger.info(
            "Executing Orchestrator Node for upload: %s", state.payment_upload_id
        )
        prompt_template = load_prompt("orchestrator_prompt.txt")
        prompt = prompt_template.format(raw_text=state.raw_text)
        try:
            extraction = await self._invoke_extraction_llm(prompt)
            logger.info("Orchestrator extraction output: %s", extraction)
            return {
                "case_type": extraction.case_type,
                "customer_name": extraction.customer_name,
                "payment_amount": Decimal(str(extraction.payment_amount)),
                "payment_reference": extraction.payment_reference,
                "invoice_ids": extraction.invoice_ids,
                "allocations": extraction.allocations,
            }
        except Exception as e:
            logger.error("All LLM Extraction options failed: %s", str(e))
            return {
                "payment_status": "FAILED",
                "error_message": f"LLM Extraction failed: {str(e)}",
            }

    async def normalization_node(self, state: PaymentMatchingState) -> dict:
        """Normalizes names, invoice IDs, and payment reference (UTR)."""
        logger.info("Executing Normalization Node")
        if state.payment_status == "FAILED":
            return {}

        normalized_customer = NormalizationService.normalize_customer_name(
            state.customer_name
        )
        normalized_invoices = [
            NormalizationService.normalize_invoice_number(inv)
            for inv in state.invoice_ids
        ]
        normalized_allocations = []
        for alloc in state.allocations:
            inv_id = alloc.get("invoice_id", "")
            amt = alloc.get("amount", 0.0)
            norm_inv = NormalizationService.normalize_invoice_number(inv_id)
            normalized_allocations.append({"invoice_id": norm_inv, "amount": amt})
        normalized_reference = NormalizationService.normalize_payment_reference(
            state.payment_reference
        )

        return {
            "customer_name": normalized_customer,
            "invoice_ids": normalized_invoices,
            "allocations": normalized_allocations,
            "payment_reference": normalized_reference or None,
        }

    async def validation_node(self, state: PaymentMatchingState) -> dict:
        """Validates input payload fields and rejects duplicate UTRs."""
        logger.info("Executing Validation Node")
        if state.payment_status == "FAILED":
            return {}

        payment_data = {
            "payment_amount": float(state.payment_amount)
            if state.payment_amount
            else 0.0,
            "customer_name": state.customer_name,
            "invoice_ids": state.invoice_ids,
            "allocations": state.allocations,
        }
        try:
            ValidationService.validate_payment(payment_data)
        except ValidationException as e:
            logger.warning("Payment Validation failed: %s", str(e))
            # Set upload record status to FAILED in DB
            upload = await self.payment_upload_repository.get_by_id(
                state.payment_upload_id
            )
            if upload:
                upload.status = "FAILED"
                upload.error_message = str(e)
                await self.payment_upload_repository.update_payment_upload(upload)
            return {
                "payment_status": "FAILED",
                "error_message": str(e),
            }

        # Duplicate UTR check (skip when no reference was extracted)
        if state.payment_reference:
            existing = await self.payment_creation_service.payment_repository.find_active_by_reference(
                state.payment_reference
            )
            if existing:
                error_message = (
                    f"DUPLICATE_PAYMENT: UTR '{state.payment_reference}' "
                    "already exists on previous payment"
                )
                logger.warning(error_message)
                upload = await self.payment_upload_repository.get_by_id(
                    state.payment_upload_id
                )
                if upload:
                    upload.status = "FAILED"
                    upload.error_message = error_message
                    await self.payment_upload_repository.update_payment_upload(upload)
                return {
                    "payment_status": "FAILED",
                    "error_message": error_message,
                }

        return {}

    async def payment_creation_node(self, state: PaymentMatchingState) -> dict:
        """Creates the initial Payment record."""
        logger.info("Executing Payment Creation Node")
        # Ensure date is populated (we can default to today or look it up)
        payment_date = datetime.now().date()
        payment = await self.payment_creation_service.create_payment_record(
            payment_upload_id=state.payment_upload_id,
            customer_name_original=state.customer_name or "Unknown",
            payment_amount=float(state.payment_amount),
            payment_date=payment_date,
            payment_reference=state.payment_reference,
            status="PROCESSING",
        )
        return {
            "payment_id": payment.id,
            "payment_status": "PROCESSING",
        }

    async def matching_node(self, state: PaymentMatchingState) -> dict:
        """Performs exact deterministic matching."""
        logger.info("Executing Matching Node")
        result = await self.matching_service.find_exact_matches(
            customer_name=state.customer_name,
            invoice_ids=state.invoice_ids,
        )
        if result["status"] == "MATCH_FOUND":
            return {
                "matched_customer_id": result["matched_customer_id"],
                "matched_invoice_ids": result["matched_invoice_ids"],
                "confidence": 100.0,
                "decision_type": state.case_type,
            }
        else:
            return {
                "matched_customer_id": result[
                    "matched_customer_id"
                ],  # customer might have resolved exactly
            }

    async def candidate_search_node(self, state: PaymentMatchingState) -> dict:
        """Queries candidates for fuzzy matching."""
        logger.info("Executing Candidate Search Node")
        result = await self.candidate_search_service.search_candidates(
            invoice_ids_exist=bool(state.invoice_ids),
            resolved_customer_id=state.matched_customer_id,
        )
        return {
            "candidates": result["candidates"],
        }

    async def fuzzy_matching_node(self, state: PaymentMatchingState) -> dict:
        """Calculates fuzzy similarity matching scores against candidates."""
        logger.info("Executing Fuzzy Matching Node")
        if not state.invoice_ids:
            # Mode 2: Customer Fuzzy Matching
            result = FuzzyMatchingService.fuzzy_match_customer(
                extracted_customer_name=state.customer_name or "",
                candidates=state.candidates,
            )
            return {
                "matched_customer_id": UUID(result["candidate_customer_id"])
                if result["candidate_customer_id"]
                else None,
                "confidence": result["customer_score"],
            }
        else:
            # Mode 1: Invoice Fuzzy Matching
            result = FuzzyMatchingService.fuzzy_match_invoice(
                extracted_invoice_ids=state.invoice_ids,
                extracted_customer_name=state.customer_name,
                candidates=state.candidates,
            )
            # Find candidate invoice's customer details to set matched_customer_id
            matched_inv_id = result["candidate_invoice_id"]
            matched_cust_id = None
            if matched_inv_id:
                # Retrieve invoice to resolve customer ID
                inv = await self.matching_service.invoice_repository.get_by_id(
                    UUID(matched_inv_id)
                )
                if inv:
                    matched_cust_id = inv.customer_id

            return {
                "matched_invoice_ids": [matched_inv_id] if matched_inv_id else [],
                "matched_customer_id": matched_cust_id,
                # Store intermediate scores in state temporarily if needed, or confidence does it
                "confidence": (result["invoice_score"] * 0.7)
                + (result["customer_score"] * 0.3),
            }

    async def confidence_node(self, state: PaymentMatchingState) -> dict:
        """Evaluates confidence levels and decides decision outcome routing."""
        logger.info("Executing Confidence Node")
        # Retrieve intermediate scores
        _score_eval = ConfidenceService.evaluate_confidence(
            invoice_ids_exist=bool(state.invoice_ids),
            # We already calculated combined score in fuzzy_matching node and stored it in state.confidence
            invoice_score=state.confidence or 0.0,
            customer_score=state.confidence or 0.0,
        )

        confidence_val = state.confidence or 0.0
        status = "AUTO_APPROVED" if confidence_val >= 95.0 else "REVIEW_REQUIRED"

        return {
            "confidence": confidence_val,
            "decision_type": status,
            "review_required": (status == "REVIEW_REQUIRED"),
            "payment_status": "REVIEW_REQUIRED"
            if status == "REVIEW_REQUIRED"
            else "PROCESSING",
        }

    async def review_node(self, state: PaymentMatchingState) -> dict:
        """Pushes ambiguous items to the review queue."""
        logger.info("Executing Review Node for payment: %s", state.payment_id)
        # 1. Create review item
        review_item = await self.review_service.create_review_item(
            payment_id=state.payment_id,
            review_reason="Ambiguous matching confidence (%.1f%%)."
            % (state.confidence or 0.0),
            confidence=state.confidence or 0.0,
        )

        # 2. Update upload status to REVIEW_REQUIRED
        upload = await self.payment_upload_repository.get_by_id(state.payment_upload_id)
        if upload:
            upload.status = "REVIEW_REQUIRED"
            await self.payment_upload_repository.update_payment_upload(upload)

        # 3. Update payment status to REVIEW_REQUIRED
        payment = await self.payment_creation_service.payment_repository.get_by_id(
            state.payment_id
        )
        if payment:
            payment.status = "REVIEW_REQUIRED"
            if state.matched_customer_id:
                payment.customer_id = state.matched_customer_id
            await self.payment_creation_service.payment_repository.update_payment(
                payment
            )

        return {
            "review_id": review_item.id,
            "payment_status": "REVIEW_REQUIRED",
        }

    async def settlement_node(self, state: PaymentMatchingState) -> dict:
        """Applies settlement records and updates DB states in a transaction."""
        logger.info("Executing Settlement Node")
        # Greedily allocate using SettlementService
        explicit_allocations = None
        if state.allocations:
            # Map invoice numbers to UUIDs
            explicit_allocations = []
            for alloc in state.allocations:
                norm_num = NormalizationService.normalize_invoice_number(
                    alloc["invoice_id"]
                )
                inv = await self.settlement_service.invoice_repository.get_by_number(
                    norm_num
                )
                if inv:
                    explicit_allocations.append(
                        {
                            "invoice_id": str(inv.id),
                            "amount": float(alloc["amount"]),
                        }
                    )

        # Settle
        summary = await self.settlement_service.settle_payment(
            payment_id=state.payment_id,
            resolved_customer_id=state.matched_customer_id,
            explicit_allocations=explicit_allocations,
            invoice_numbers_filter=state.invoice_ids
            if not explicit_allocations
            else None,
            decision_status="AUTO_APPROVED",
            decision_reason=f"System automatically matched payment with confidence {state.confidence or 100:.1f}%.",
        )

        # Update PaymentUpload status to MATCHED
        upload = await self.payment_upload_repository.get_by_id(state.payment_upload_id)
        if upload:
            upload.status = "MATCHED"
            await self.payment_upload_repository.update_payment_upload(upload)

        return {
            "settlement_result": summary,
            "payment_status": "SETTLED",
        }

    async def reject_node(self, state: PaymentMatchingState) -> dict:
        """Handles rejection of payments with low confidence scores."""
        logger.info("Executing Reject Node for payment: %s", state.payment_id)

        # 1. Update PaymentUpload status to FAILED
        upload = await self.payment_upload_repository.get_by_id(state.payment_upload_id)
        if upload:
            upload.status = "FAILED"
            upload.error_message = (
                "Rejected due to low matching confidence (%.1f%%)."
                % (state.confidence or 0.0)
            )
            await self.payment_upload_repository.update_payment_upload(upload)

        # 2. Update Payment status to REJECTED
        payment = None
        if state.payment_id:
            payment = await self.payment_creation_service.payment_repository.get_by_id(
                state.payment_id
            )
            if payment:
                payment.status = "REJECTED"
                await self.payment_creation_service.payment_repository.update_payment(
                    payment
                )

        # 3. Create Matching Decision record
        if state.payment_id:
            await self.settlement_service.matching_decision_repository.create_decision(
                payment_id=state.payment_id,
                decision_type="NO_INVOICE"
                if not state.invoice_ids
                else "SINGLE_INVOICE",
                confidence=state.confidence or 0.0,
                decision_reason="Rejected due to low matching confidence (%.1f%%)."
                % (state.confidence or 0.0),
                decision_status="REJECTED",
                created_by=None,
            )

        # 4. Record Audit Logs
        await self.settlement_service.audit_service.log_event(
            action="PAYMENT_REJECTED",
            entity_type="Payment",
            entity_id=state.payment_id,
            user_id=upload.uploaded_by if upload else None,
            metadata={"confidence": state.confidence},
        )

        return {
            "payment_status": "FAILED",
        }

    # --- Routing Helper Methods ---

    def route_after_validation(self, state: PaymentMatchingState) -> str:
        """Routes step transition based on validation outcome."""
        if state.payment_status == "FAILED":
            return "invalid"
        return "valid"

    def route_after_matching(self, state: PaymentMatchingState) -> str:
        """Routes based on whether direct match was resolved."""
        if state.confidence == 100.0:
            return "settle"
        return "search"

    def route_after_confidence(self, state: PaymentMatchingState) -> str:
        """Routes based on threshold levels."""
        if state.decision_type == "AUTO_APPROVED":
            return "settle"
        elif state.decision_type == "REVIEW_REQUIRED":
            return "review"
        else:
            return "reject"
