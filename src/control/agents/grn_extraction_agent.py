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
from src.core.services.grn_creation_service import GrnCreationService
from src.core.services.grn_item_service import GrnItemService
from src.core.services.grn_link_service import GrnLinkService
from src.core.services.normalization_service import NormalizationService
from src.core.services.pdf_extraction_service import PDFExtractionService
from src.core.services.validation_service import ValidationService
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.grn_batch_repository import GrnBatchRepository
from src.data.repositories.grn_repository import GrnRepository
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository
from src.observability.logging.logger import logger
from src.schemas.goods_receipt_note import ExtractedGrnSchema


class GrnUploadState(BaseModel):
    batch_id: UUID
    file_name: str
    raw_text: str = ""
    extracted_grn: dict | None = None
    normalized_grn_number: str | None = None
    normalized_po_number: str | None = None
    grn_id: UUID | None = None
    validation_passed: bool = False
    duplicate_found: bool = False
    existing_grn_id: UUID | None = None
    review_required: bool = False
    review_reason: str | None = None
    batch_status: str = "PROCESSING"


PROMPTS_DIR = pathlib.Path(__file__).parent / "prompts"
EXTRACTION_PROMPT = (PROMPTS_DIR / "grn_extraction_prompt.txt").read_text(
    encoding="utf-8"
)


async def pdf_extraction_node(
    state: GrnUploadState, config: RunnableConfig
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
        logger.error("Error in GRN pdf_extraction_node: %s", str(e))
        return {"review_required": True, "review_reason": "EXTRACTION_FAILED"}


async def ai_extraction_node(
    state: GrnUploadState, config: RunnableConfig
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
                    "Attempting GRN extraction with OpenRouter model: %s", model
                )
                llm = ChatOpenAI(
                    openai_api_base="https://openrouter.ai/api/v1",
                    openai_api_key=openrouter_key.strip(),
                    model=model,
                    max_tokens=1000,
                    temperature=0.0,
                )
                structured_llm = llm.with_structured_output(ExtractedGrnSchema)
                prompt = ChatPromptTemplate.from_template(EXTRACTION_PROMPT)
                chain = prompt | structured_llm
                result = await chain.ainvoke({"grn_text": state.raw_text})
                return {"extracted_grn": result.model_dump()}
            except Exception as e:
                logger.warning(
                    "OpenRouter GRN extraction failed with model %s: %s",
                    model,
                    str(e),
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
            structured_llm = llm.with_structured_output(ExtractedGrnSchema)
            prompt = ChatPromptTemplate.from_template(EXTRACTION_PROMPT)
            chain = prompt | structured_llm
            result = await chain.ainvoke({"grn_text": state.raw_text})
            return {"extracted_grn": result.model_dump()}
        except Exception as e:
            logger.error("Direct Gemini GRN extraction failed: %s", str(e))

    for groq_label, groq_key in iter_groq_api_keys():
        try:
            llm = ChatOpenAI(
                openai_api_base="https://api.groq.com/openai/v1",
                openai_api_key=groq_key,
                model=settings.GROQ_MODEL_NAME,
                max_tokens=1000,
                temperature=0.0,
            )
            structured_llm = llm.with_structured_output(
                ExtractedGrnSchema, method="function_calling"
            )
            prompt = ChatPromptTemplate.from_template(EXTRACTION_PROMPT)
            chain = prompt | structured_llm
            result = await chain.ainvoke({"grn_text": state.raw_text})
            logger.info("%s GRN extraction succeeded.", groq_label)
            return {"extracted_grn": result.model_dump()}
        except Exception as e:
            logger.error("%s GRN extraction failed: %s", groq_label, str(e))

    return {"review_required": True, "review_reason": "LLM_UNAVAILABLE"}


async def normalization_node(
    state: GrnUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if state.review_required or not state.extracted_grn:
        return {}

    updated = {**state.extracted_grn}
    updated["grn_number"] = (
        NormalizationService.normalize_grn_number(updated.get("grn_number")) or ""
    )
    updated["po_number"] = NormalizationService.normalize_po_number(
        updated.get("po_number")
    )

    def try_parse_date_string(date_str: str) -> str:
        import dateutil.parser

        try:
            return dateutil.parser.parse(date_str).date().isoformat()
        except Exception:
            return date_str

    if updated.get("grn_date"):
        updated["grn_date"] = try_parse_date_string(updated["grn_date"])

    return {
        "normalized_grn_number": updated["grn_number"],
        "normalized_po_number": updated.get("po_number"),
        "extracted_grn": updated,
    }


async def validation_node(
    state: GrnUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if state.review_required or not state.extracted_grn:
        return {}

    try:
        ValidationService.validate_grn(state.extracted_grn)
        return {"validation_passed": True}
    except ValidationException as e:
        logger.warning("GRN validation failed: %s", str(e))
        reason = "VALIDATION_FAILED"
        msg = str(e).lower()
        if "date" in msg:
            reason = "INVALID_DATE"
        return {
            "validation_passed": False,
            "review_required": True,
            "review_reason": reason,
        }


async def duplicate_detection_node(
    state: GrnUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if state.review_required or not state.normalized_grn_number:
        return {}

    db = config["configurable"]["db"]
    grn_repo = GrnRepository(db)
    existing = await grn_repo.find_by_grn_number(state.normalized_grn_number)
    if existing:
        return {
            "duplicate_found": True,
            "existing_grn_id": existing[0].id,
            "review_required": True,
            "review_reason": "DUPLICATE_GRN",
        }
    return {"duplicate_found": False}


def _build_grn_creation_service(db) -> GrnCreationService:
    grn_repo = GrnRepository(db)
    return GrnCreationService(
        grn_repository=grn_repo,
        grn_link_service=GrnLinkService(
            grn_repository=grn_repo,
            purchase_order_repository=PurchaseOrderRepository(db),
        ),
    )


async def grn_creation_node(
    state: GrnUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if state.review_required or not state.extracted_grn:
        return {}

    db = config["configurable"]["db"]
    user_id = config["configurable"]["user_id"]
    audit_service = AuditService(AuditRepository(db))
    grn_service = _build_grn_creation_service(db)

    from datetime import date

    ext = state.extracted_grn
    grn_date = date.fromisoformat(ext["grn_date"])

    grn = await grn_service.create_grn(
        grn_number=state.normalized_grn_number or ext["grn_number"],
        grn_date=grn_date,
        po_number=state.normalized_po_number or ext.get("po_number"),
        notes=ext.get("notes"),
        batch_id=state.batch_id,
        source_file_path=config["configurable"].get("source_file_path"),
        source_file_name=config["configurable"].get("source_file_name")
        or state.file_name,
        auto_link=True,
    )

    await audit_service.log_action(
        action="GOODS_RECEIPT_NOTE_CREATED",
        entity_type="GoodsReceiptNote",
        entity_id=grn.id,
        user_id=user_id,
        metadata={
            "grn_number": grn.grn_number,
            "po_number": grn.po_number,
            "status": grn.status,
            "po_id": str(grn.po_id) if grn.po_id else None,
        },
    )

    return {"grn_id": grn.id}


async def grn_item_creation_node(
    state: GrnUploadState, config: RunnableConfig
) -> dict[str, Any]:
    if state.review_required or not state.grn_id or not state.extracted_grn:
        return {}

    db = config["configurable"]["db"]
    item_service = GrnItemService(GrnRepository(db))
    items = state.extracted_grn.get("grn_items", [])
    await item_service.create_items(state.grn_id, items)
    return {}


async def audit_node(state: GrnUploadState, config: RunnableConfig) -> dict[str, Any]:
    return {}


async def batch_update_node(
    state: GrnUploadState, config: RunnableConfig
) -> dict[str, Any]:
    import json

    db = config["configurable"]["db"]
    file_id = config["configurable"]["file_id"]
    batch_repo = GrnBatchRepository(db)
    batch = await batch_repo.get_by_id(state.batch_id)
    if not batch:
        return {}

    batch.processed_files += 1

    if state.review_required:
        batch.failed_count += 1
        error_payload: dict[str, Any] = {
            "reason": state.review_reason or "VALIDATION_FAILED",
            "raw_text": state.raw_text or "",
        }
        if state.review_reason == "DUPLICATE_GRN" and state.existing_grn_id:
            error_payload["existing_grn_id"] = str(state.existing_grn_id)
            logger.info(
                "Rejecting duplicate GRN for file %s; existing GRN %s",
                file_id,
                state.existing_grn_id,
            )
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
    state: GrnUploadState,
) -> Literal["ai_extraction", "audit"]:
    return "audit" if state.review_required else "ai_extraction"


def route_after_ai(
    state: GrnUploadState,
) -> Literal["normalization", "audit"]:
    return "audit" if state.review_required else "normalization"


def route_after_validation(
    state: GrnUploadState,
) -> Literal["duplicate_detection", "audit"]:
    return "duplicate_detection" if state.validation_passed else "audit"


def route_after_duplicate(
    state: GrnUploadState,
) -> Literal["grn_creation", "audit"]:
    return "audit" if state.duplicate_found else "grn_creation"


def create_grn_agent_graph():
    workflow = StateGraph(GrnUploadState)

    workflow.add_node("pdf_extraction", pdf_extraction_node)
    workflow.add_node("ai_extraction", ai_extraction_node)
    workflow.add_node("normalization", normalization_node)
    workflow.add_node("validation", validation_node)
    workflow.add_node("duplicate_detection", duplicate_detection_node)
    workflow.add_node("grn_creation", grn_creation_node)
    workflow.add_node("grn_item_creation", grn_item_creation_node)
    workflow.add_node("audit", audit_node)
    workflow.add_node("batch_update", batch_update_node)

    workflow.set_entry_point("pdf_extraction")
    workflow.add_conditional_edges(
        "pdf_extraction",
        route_after_pdf,
        {"ai_extraction": "ai_extraction", "audit": "audit"},
    )
    workflow.add_conditional_edges(
        "ai_extraction",
        route_after_ai,
        {"normalization": "normalization", "audit": "audit"},
    )
    workflow.add_edge("normalization", "validation")
    workflow.add_conditional_edges(
        "validation",
        route_after_validation,
        {
            "duplicate_detection": "duplicate_detection",
            "audit": "audit",
        },
    )
    workflow.add_conditional_edges(
        "duplicate_detection",
        route_after_duplicate,
        {"grn_creation": "grn_creation", "audit": "audit"},
    )
    workflow.add_edge("grn_creation", "grn_item_creation")
    workflow.add_edge("grn_item_creation", "audit")
    workflow.add_edge("audit", "batch_update")
    workflow.add_edge("batch_update", END)

    return workflow.compile()


grn_agent_graph = create_grn_agent_graph()
