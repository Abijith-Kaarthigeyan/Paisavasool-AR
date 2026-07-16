import pathlib
from typing import Any, Literal
from uuid import UUID

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from langgraph.graph import END, StateGraph
from pydantic import BaseModel

from src.config.settings import settings
from src.core.exceptions.business_exceptions import ValidationException
from src.core.llm.groq_keys import iter_groq_api_keys
from src.core.services.audit_service import AuditService
from src.core.services.customer_resolution_service import CustomerResolutionService
from src.core.services.normalization_service import NormalizationService
from src.core.services.pdf_extraction_service import PDFExtractionService
from src.core.services.po_link_service import PoLinkService
from src.core.services.purchase_order_creation_service import (
    PurchaseOrderCreationService,
)
from src.core.services.purchase_order_item_service import PurchaseOrderItemService
from src.core.services.review_service import ReviewService
from src.core.services.validation_service import ValidationService
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.customer_repository import CustomerRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.purchase_order_batch_repository import (
    PurchaseOrderBatchRepository,
)
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository
from src.data.repositories.review_repository import ReviewRepository
from src.observability.logging.logger import logger
from src.schemas.purchase_order import ExtractedPurchaseOrderSchema


class PoUploadState(BaseModel):
    batch_id: UUID
    file_name: str
    raw_text: str = ""
    extracted_po: dict | None = None
    normalized_po_number: str | None = None
    normalized_customer_name: str | None = None
    customer_id: UUID | None = None
    po_id: UUID | None = None
    validation_passed: bool = False
    duplicate_found: bool = False
    existing_po_id: UUID | None = None
    review_item_id: UUID | None = None
    review_required: bool = False
    review_reason: str | None = None
    batch_status: str = "PROCESSING"


PROMPTS_DIR = pathlib.Path(__file__).parent / "prompts"
EXTRACTION_PROMPT = (PROMPTS_DIR / "po_extraction_prompt.txt").read_text(encoding="utf-8")


async def pdf_extraction_node(
    state: PoUploadState, config: RunnableConfig
) -> dict[str, Any]:
    pdf_bytes = config["configurable"].get("pdf_bytes")
    if not pdf_bytes:
        return {"review_required": True, "review_reason": "EXTRACTION_FAILED"}
    try:
        raw_text = PDFExtractionService.extract_text(pdf_bytes)
        if not raw_text:
            return {"review_required": True, "review_reason": "EXTRACTION_FAILED"}
        return {"raw_text": raw_text}
    except Exception as e:
        logger.error("Error in PO pdf_extraction_node: %s", str(e))
        return {"review_required": True, "review_reason": "EXTRACTION_FAILED"}


async def ai_extraction_node(
    state: PoUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if state.review_required:
        return {}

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
                    "Attempting PO extraction with OpenRouter model: %s", model
                )
                llm = ChatOpenAI(
                    openai_api_base="https://openrouter.ai/api/v1",
                    openai_api_key=openrouter_key.strip(),
                    model=model,
                    max_tokens=1000,
                    temperature=0.0,
                )
                structured_llm = llm.with_structured_output(ExtractedPurchaseOrderSchema)
                prompt = ChatPromptTemplate.from_template(EXTRACTION_PROMPT)
                chain = prompt | structured_llm
                result = await chain.ainvoke({"po_text": state.raw_text})
                return {"extracted_po": result.model_dump()}
            except Exception as e:
                logger.warning(
                    "OpenRouter PO extraction failed with model %s: %s", model, str(e)
                )

    if (
        direct_gemini_key
        and not direct_gemini_key.startswith("mock-")
        and direct_gemini_key.strip() != ""
    ):
        try:
            llm = ChatGoogleGenerativeAI(
                google_api_key=direct_gemini_key.strip(),
                model=settings.GEMINI_MODEL_NAME,
                temperature=0.0,
            )
            structured_llm = llm.with_structured_output(ExtractedPurchaseOrderSchema)
            prompt = ChatPromptTemplate.from_template(EXTRACTION_PROMPT)
            chain = prompt | structured_llm
            result = await chain.ainvoke({"po_text": state.raw_text})
            return {"extracted_po": result.model_dump()}
        except Exception as e:
            logger.error("Direct Gemini PO extraction failed: %s", str(e))

    for groq_label, groq_key in iter_groq_api_keys():
        try:
            llm = ChatOpenAI(
                openai_api_base="https://api.groq.com/openai/v1",
                openai_api_key=groq_key,
                model=settings.GROQ_MODEL_NAME,
                max_tokens=1000,
                temperature=0.0,
            )
            structured_llm = llm.with_structured_output(ExtractedPurchaseOrderSchema)
            prompt = ChatPromptTemplate.from_template(EXTRACTION_PROMPT)
            chain = prompt | structured_llm
            result = await chain.ainvoke({"po_text": state.raw_text})
            logger.info("%s PO extraction succeeded.", groq_label)
            return {"extracted_po": result.model_dump()}
        except Exception as e:
            logger.error("%s PO extraction failed: %s", groq_label, str(e))

    return {"review_required": True, "review_reason": "LLM_UNAVAILABLE"}


async def normalization_node(
    state: PoUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if state.review_required or not state.extracted_po:
        return {}

    updated = {**state.extracted_po}
    updated["po_number"] = NormalizationService.normalize_po_number(
        updated.get("po_number")
    ) or ""
    updated["customer_name"] = NormalizationService.normalize_customer_name(
        updated.get("customer_name", "")
    )

    def try_parse_date_string(date_str: str) -> str:
        import dateutil.parser

        try:
            return dateutil.parser.parse(date_str).date().isoformat()
        except Exception:
            return date_str

    if updated.get("po_date"):
        updated["po_date"] = try_parse_date_string(updated["po_date"])

    return {
        "normalized_po_number": updated["po_number"],
        "normalized_customer_name": updated["customer_name"],
        "extracted_po": updated,
    }


async def validation_node(state: PoUploadState, config: RunnableConfig) -> dict[str, Any]:
    if state.review_required or not state.extracted_po:
        return {}

    try:
        ValidationService.validate_purchase_order(state.extracted_po)
        return {"validation_passed": True}
    except ValidationException as e:
        logger.warning("PO validation failed: %s", str(e))
        reason = "VALIDATION_FAILED"
        msg = str(e).lower()
        if "total" in msg or "sum" in msg:
            reason = "INVALID_TOTAL"
        elif "date" in msg:
            reason = "INVALID_DATE"
        return {
            "validation_passed": False,
            "review_required": True,
            "review_reason": reason,
        }


async def customer_resolution_node(
    state: PoUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if state.review_required or not state.extracted_po:
        return {}

    db = config["configurable"]["db"]
    user_id = config["configurable"]["user_id"]
    customer_repo = CustomerRepository(db)
    audit_repo = AuditRepository(db)
    customer_service = CustomerResolutionService(customer_repo)
    audit_service = AuditService(audit_repo)

    ext = state.extracted_po
    customer, created = await customer_service.resolve_customer(
        ext.get("customer_name", "UNKNOWN"),
        email=ext.get("customer_email"),
        phone=ext.get("customer_phone"),
        billing_address=ext.get("customer_address"),
    )

    if created:
        await audit_service.log_action(
            action="CUSTOMER_CREATED",
            entity_type="Customer",
            entity_id=customer.id,
            user_id=user_id,
            metadata={"customer_name": customer.customer_name},
        )
    else:
        await audit_service.log_action(
            action="CUSTOMER_REUSED",
            entity_type="Customer",
            entity_id=customer.id,
            user_id=user_id,
            metadata={"customer_name": customer.customer_name},
        )

    return {"customer_id": customer.id}


async def duplicate_detection_node(
    state: PoUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if (
        state.review_required
        or not state.customer_id
        or not state.normalized_po_number
    ):
        return {}

    db = config["configurable"]["db"]
    po_repo = PurchaseOrderRepository(db)
    existing = await po_repo.find_by_customer_and_po_number(
        state.customer_id,
        state.normalized_po_number,
    )
    if existing:
        return {
            "duplicate_found": True,
            "existing_po_id": existing[0].id,
            "review_required": True,
            "review_reason": "DUPLICATE_PO",
        }
    return {"duplicate_found": False}


def _build_po_creation_service(db) -> PurchaseOrderCreationService:
    po_repo = PurchaseOrderRepository(db)
    return PurchaseOrderCreationService(
        purchase_order_repository=po_repo,
        po_link_service=PoLinkService(
            purchase_order_repository=po_repo,
            invoice_repository=InvoiceRepository(db),
        ),
    )


async def po_creation_node(
    state: PoUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if state.review_required or not state.customer_id or not state.extracted_po:
        return {}

    db = config["configurable"]["db"]
    user_id = config["configurable"]["user_id"]
    audit_service = AuditService(AuditRepository(db))
    po_service = _build_po_creation_service(db)

    from datetime import date

    ext = state.extracted_po
    po_date = date.fromisoformat(ext["po_date"])

    purchase_order = await po_service.create_purchase_order(
        po_number=state.normalized_po_number or ext["po_number"],
        customer_id=state.customer_id,
        po_date=po_date,
        currency=ext["currency"],
        subtotal_amount=ext["subtotal_amount"],
        tax_amount=ext["tax_amount"],
        total_amount=ext["total_amount"],
        batch_id=state.batch_id,
    )

    await audit_service.log_action(
        action="PURCHASE_ORDER_CREATED",
        entity_type="PurchaseOrder",
        entity_id=purchase_order.id,
        user_id=user_id,
        metadata={
            "po_number": purchase_order.po_number,
            "total_amount": purchase_order.total_amount,
        },
    )

    return {"po_id": purchase_order.id}


async def po_item_creation_node(
    state: PoUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if state.review_required or not state.po_id or not state.extracted_po:
        return {}

    db = config["configurable"]["db"]
    item_service = PurchaseOrderItemService(PurchaseOrderRepository(db))
    items = state.extracted_po.get("po_items", [])
    await item_service.create_items(state.po_id, items)
    return {}


async def review_queue_node(
    state: PoUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if not state.review_required:
        return {}

    db = config["configurable"]["db"]
    user_id = config["configurable"]["user_id"]
    file_id = config["configurable"]["file_id"]
    review_service = ReviewService(ReviewRepository(db))
    audit_service = AuditService(AuditRepository(db))

    review_item = await review_service.create_review_item(
        batch_id=state.batch_id,
        invoice_id=None,
        review_reason=state.review_reason or "VALIDATION_FAILED",
        batch_file_id=file_id,
    )

    await audit_service.log_action(
        action="REVIEW_CREATED",
        entity_type="ReviewQueue",
        entity_id=review_item.id,
        user_id=user_id,
        metadata={"review_reason": review_item.review_reason},
    )
    return {"review_item_id": review_item.id}


async def audit_node(state: PoUploadState, config: RunnableConfig) -> dict[str, Any]:
    return {}


async def batch_update_node(
    state: PoUploadState, config: RunnableConfig
) -> dict[str, Any]:
    import json

    db = config["configurable"]["db"]
    file_id = config["configurable"]["file_id"]
    batch_repo = PurchaseOrderBatchRepository(db)
    batch = await batch_repo.get_by_id(state.batch_id)
    if not batch:
        return {}

    batch.processed_files += 1

    if state.review_required and state.review_reason == "DUPLICATE_PO":
        batch.pending_review_count += 1
        error_payload = {
            "reason": "DUPLICATE_PO",
            "review_item_id": str(state.review_item_id)
            if state.review_item_id
            else None,
            "existing_po_id": str(state.existing_po_id)
            if state.existing_po_id
            else None,
            "raw_text": state.raw_text or "",
        }
        await batch_repo.update_batch_file_status(
            file_id=file_id,
            status="PENDING_REVIEW",
            error_message=json.dumps(error_payload),
        )
    elif state.review_required:
        batch.failed_count += 1
        error_payload = {
            "reason": state.review_reason or "VALIDATION_FAILED",
            "raw_text": state.raw_text or "",
        }
        await batch_repo.update_batch_file_status(
            file_id=file_id,
            status="FAILED",
            error_message=json.dumps(error_payload),
        )
    else:
        batch.success_count += 1
        await batch_repo.update_batch_file_status(file_id=file_id, status="IMPORTED")

    await batch_repo.update_batch(batch)
    return {}


def route_after_pdf(
    state: PoUploadState,
) -> Literal["ai_extraction", "review_queue_node"]:
    return "review_queue_node" if state.review_required else "ai_extraction"


def route_after_ai(
    state: PoUploadState,
) -> Literal["normalization", "review_queue_node"]:
    return "review_queue_node" if state.review_required else "normalization"


def route_after_validation(
    state: PoUploadState,
) -> Literal["customer_resolution", "review_queue_node"]:
    return "customer_resolution" if state.validation_passed else "review_queue_node"


def route_after_duplicate(
    state: PoUploadState,
) -> Literal["po_creation", "review_queue_node"]:
    return "review_queue_node" if state.duplicate_found else "po_creation"


def create_po_agent_graph():
    workflow = StateGraph(PoUploadState)

    workflow.add_node("pdf_extraction", pdf_extraction_node)
    workflow.add_node("ai_extraction", ai_extraction_node)
    workflow.add_node("normalization", normalization_node)
    workflow.add_node("validation", validation_node)
    workflow.add_node("customer_resolution", customer_resolution_node)
    workflow.add_node("duplicate_detection", duplicate_detection_node)
    workflow.add_node("po_creation", po_creation_node)
    workflow.add_node("po_item_creation", po_item_creation_node)
    workflow.add_node("review_queue_node", review_queue_node)
    workflow.add_node("audit", audit_node)
    workflow.add_node("batch_update", batch_update_node)

    workflow.set_entry_point("pdf_extraction")
    workflow.add_conditional_edges(
        "pdf_extraction",
        route_after_pdf,
        {"ai_extraction": "ai_extraction", "review_queue_node": "review_queue_node"},
    )
    workflow.add_conditional_edges(
        "ai_extraction",
        route_after_ai,
        {"normalization": "normalization", "review_queue_node": "review_queue_node"},
    )
    workflow.add_edge("normalization", "validation")
    workflow.add_conditional_edges(
        "validation",
        route_after_validation,
        {
            "customer_resolution": "customer_resolution",
            "review_queue_node": "review_queue_node",
        },
    )
    workflow.add_edge("customer_resolution", "duplicate_detection")
    workflow.add_conditional_edges(
        "duplicate_detection",
        route_after_duplicate,
        {"po_creation": "po_creation", "review_queue_node": "review_queue_node"},
    )
    workflow.add_edge("po_creation", "po_item_creation")
    workflow.add_edge("po_item_creation", "audit")
    workflow.add_edge("review_queue_node", "audit")
    workflow.add_edge("audit", "batch_update")
    workflow.add_edge("batch_update", END)

    return workflow.compile()


po_agent_graph = create_po_agent_graph()
