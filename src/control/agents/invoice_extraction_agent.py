import time
from typing import Any, Literal
from uuid import UUID

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, StateGraph
from pydantic import BaseModel

from src.config.settings import settings
from src.core.exceptions.business_exceptions import (
    DuplicateInvoiceException,
    ValidationException,
)
from src.core.services.audit_service import AuditService
from src.core.services.customer_resolution_service import CustomerResolutionService
from src.core.services.duplicate_detection_service import DuplicateDetectionService
from src.core.services.invoice_creation_service import InvoiceCreationService
from src.core.services.invoice_item_service import InvoiceItemService
from src.core.services.normalization_service import NormalizationService
from src.core.services.pdf_extraction_service import PDFExtractionService
from src.core.services.review_service import ReviewService
from src.core.services.validation_service import ValidationService
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.batch_repository import BatchRepository
from src.data.repositories.customer_repository import CustomerRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.review_repository import ReviewRepository
from src.observability.logging.logger import logger
from src.schemas.invoice import ExtractedInvoiceSchema


# LangGraph Agent State
class InvoiceUploadState(BaseModel):
    batch_id: UUID
    file_name: str
    raw_text: str = ""
    extracted_invoice: dict | None = None
    normalized_invoice_number: str | None = None
    normalized_customer_name: str | None = None
    customer_id: UUID | None = None
    invoice_id: UUID | None = None
    validation_passed: bool = False
    duplicate_found: bool = False
    review_required: bool = False
    review_reason: str | None = None
    batch_status: str = "PROCESSING"


EXTRACTION_PROMPT = """You are an expert financial invoice extraction AI.
Extract the structured fields from the raw text of the invoice provided below.

Invoice Text:
{invoice_text}

Provide output matching the structured schema exactly.
Make sure to extract the customer's email (customer_email), phone number (customer_phone), and billing address (customer_address) if they are present in the invoice text.
If detailed invoice items are not listed in the invoice, leave the invoice_items list empty and make sure to capture the subtotal_amount.
"""


def get_fallback_extraction(text: str) -> dict[str, Any]:
    """Fallback parser to mock or regex-parse invoice fields if LLM is unavailable or offline."""
    logger.info("Running regex/fallback invoice parser")
    # Simple regex parsing for demo or testing purposes
    inv_num_match = re_find(r"(?i)Invoice\s*(?:No|Number)?:?\s*([^\n\r]+)", text)
    cust_match = re_find(r"(?i)Customer:?\s*\n?([^\n\r]+)", text)
    inv_date_match = re_find(r"(?i)Invoice\s*Date:?\s*\n?([^\n\r]+)", text)
    due_date_match = re_find(r"(?i)Due\s*Date:?\s*\n?([^\n\r]+)", text)
    currency_match = re_find(r"(?i)Currency:?\s*([A-Z]{3})", text) or "INR"
    email_match = re_find(
        r"(?i)Email:?\s*([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})", text
    )
    phone_match = re_find(r"(?i)Phone:?\s*([+0-9\s-]+)", text)
    address_match = re_find(r"(?i)Address:?\s*\n?([^\n\r]+)", text)

    # Try parsing amounts
    total_match = re_find(r"(?i)Total:?\s*([0-9.,]+)", text)
    tax_match = re_find(r"(?i)Tax:?\s*([0-9.,]+)", text)

    total = parse_float(total_match) or 0.0
    tax = parse_float(tax_match) or 0.0
    subtotal = total - tax

    items = []
    # If standard text format, extract items
    # Product A      50000
    # Product B      30000
    items_block = re_find_all(r"([A-Za-z0-9\s]+)\s+(\d+)\s*\n", text)
    for name, amt_str in items_block:
        name_clean = name.strip()
        if name_clean.lower() not in {
            "tax",
            "total",
            "subtotal",
            "invoice",
            "customer",
            "date",
            "due",
        }:
            amt = parse_float(amt_str) or 0.0
            items.append(
                {
                    "description": name_clean,
                    "quantity": 1,
                    "unit_price": amt,
                    "amount": amt,
                }
            )

    return {
        "invoice_number": inv_num_match or "INV-UNKNOWN",
        "customer_name": cust_match or "UNKNOWN CUSTOMER",
        "invoice_date": inv_date_match or "2026-01-01",
        "due_date": due_date_match or "2026-01-31",
        "currency": currency_match,
        "subtotal_amount": subtotal,
        "tax_amount": tax,
        "total_amount": total,
        "customer_email": email_match,
        "customer_phone": phone_match,
        "customer_address": address_match,
        "invoice_items": items,
    }


def re_find(pattern: str, text: str) -> str | None:
    import re

    match = re.search(pattern, text)
    return match.group(1).strip() if match else None


def re_find_all(pattern: str, text: str) -> list[tuple[str, str]]:
    import re

    return re.findall(pattern, text)


def parse_float(val: str | None) -> float | None:
    if not val:
        return None
    try:
        return float(val.replace(",", "").strip())
    except ValueError:
        return None


# --- GRAPH NODES ---


async def pdf_extraction_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Node to parse PDF bytes into plain text."""
    pdf_bytes = config["configurable"].get("pdf_bytes")
    if not pdf_bytes:
        return {"review_required": True, "review_reason": "EXTRACTION_FAILED"}
    try:
        raw_text = PDFExtractionService.extract_text(pdf_bytes)
        if not raw_text:
            return {"review_required": True, "review_reason": "EXTRACTION_FAILED"}
        return {"raw_text": raw_text}
    except Exception as e:
        logger.error("Error in pdf_extraction_node: %s", str(e))
        return {"review_required": True, "review_reason": "EXTRACTION_FAILED"}


async def ai_extraction_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Node using LLM to extract fields from raw text."""
    if state.review_required:
        return {}

    time.time()
    api_key = settings.GEMINI_API_KEY

    # Check if key is mock or unset
    if not api_key or api_key.startswith("mock-") or api_key == "":
        # Run fallback logic
        extracted = get_fallback_extraction(state.raw_text)
        return {"extracted_invoice": extracted}

    try:
        llm = ChatGoogleGenerativeAI(
            google_api_key=api_key, model=settings.GEMINI_MODEL_NAME, temperature=0.0
        )
        # Use structured output parsing
        structured_llm = llm.with_structured_output(ExtractedInvoiceSchema)
        prompt = ChatPromptTemplate.from_template(EXTRACTION_PROMPT)
        chain = prompt | structured_llm

        result = await chain.ainvoke({"invoice_text": state.raw_text})
        # Convert Pydantic response to dictionary
        extracted = result.model_dump()
        return {"extracted_invoice": extracted}
    except Exception as e:
        logger.error("LLM extraction failed: %s", str(e))
        # Fallback to regex before declaring failure
        try:
            extracted = get_fallback_extraction(state.raw_text)
            return {"extracted_invoice": extracted}
        except Exception:
            return {"review_required": True, "review_reason": "EXTRACTION_FAILED"}


async def normalization_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Normalizes the extracted customer name and invoice number."""
    if state.review_required or not state.extracted_invoice:
        return {}

    raw_inv_num = state.extracted_invoice.get("invoice_number", "")
    raw_cust_name = state.extracted_invoice.get("customer_name", "")

    norm_inv_num = NormalizationService.normalize_invoice_number(raw_inv_num)
    norm_cust_name = NormalizationService.normalize_customer_name(raw_cust_name)

    # Update state and also inside extracted_invoice dictionary
    updated_extracted = {**state.extracted_invoice}
    updated_extracted["invoice_number"] = norm_inv_num
    updated_extracted["customer_name"] = norm_cust_name

    # Check for date conversion sanity (convert date strings to isoformat)
    # The extraction date might be in formats like "01-Jan-2026", we convert it
    def try_parse_date_string(date_str: str) -> str:
        import dateutil.parser

        try:
            parsed_date = dateutil.parser.parse(date_str)
            return parsed_date.date().isoformat()
        except Exception:
            return date_str

    if "invoice_date" in updated_extracted:
        updated_extracted["invoice_date"] = try_parse_date_string(
            updated_extracted["invoice_date"]
        )
    if "due_date" in updated_extracted:
        updated_extracted["due_date"] = try_parse_date_string(
            updated_extracted["due_date"]
        )

    return {
        "normalized_invoice_number": norm_inv_num,
        "normalized_customer_name": norm_cust_name,
        "extracted_invoice": updated_extracted,
    }


async def validation_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Validates the invoice amount, currency, items, and dates."""
    if state.review_required or not state.extracted_invoice:
        return {}

    try:
        ValidationService.validate_invoice(state.extracted_invoice)
        return {"validation_passed": True}
    except ValidationException as e:
        logger.warning("Invoice validation failed: %s", str(e))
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


async def duplicate_detection_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Verifies that the invoice number does not already exist."""
    if state.review_required or not state.normalized_invoice_number:
        return {}

    db = config["configurable"]["db"]
    invoice_repo = InvoiceRepository(db)
    duplicate_detector = DuplicateDetectionService(invoice_repo)

    try:
        await duplicate_detector.check_duplicate(state.normalized_invoice_number)
        return {"duplicate_found": False}
    except DuplicateInvoiceException:
        return {
            "duplicate_found": True,
            "review_required": True,
            "review_reason": "DUPLICATE_INVOICE",
        }


async def customer_resolution_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Resolves or creates the Customer record in the database."""
    if state.review_required or not state.extracted_invoice:
        return {}

    db = config["configurable"]["db"]
    user_id = config["configurable"]["user_id"]
    customer_repo = CustomerRepository(db)
    audit_repo = AuditRepository(db)

    customer_service = CustomerResolutionService(customer_repo)
    audit_service = AuditService(audit_repo)

    raw_cust_name = state.extracted_invoice.get("customer_name", "UNKNOWN")
    email = state.extracted_invoice.get("customer_email")
    phone = state.extracted_invoice.get("customer_phone")
    billing_address = state.extracted_invoice.get("customer_address")
    customer, created = await customer_service.resolve_customer(
        raw_cust_name,
        email=email,
        phone=phone,
        billing_address=billing_address,
    )

    # Audit customer event inside this transaction
    if created:
        await audit_service.log_action(
            action="CUSTOMER_CREATED",
            entity_type="Customer",
            entity_id=customer.id,
            user_id=user_id,
            metadata={"customer_name": customer.customer_name},
        )
        await audit_service.log_action(
            action="ALIAS_CREATED",
            entity_type="CustomerAlias",
            entity_id=customer.id,
            user_id=user_id,
            metadata={"alias_name": customer.customer_name},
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


async def invoice_creation_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Creates the Invoice database record in PENDING state."""
    if state.review_required or not state.customer_id or not state.extracted_invoice:
        return {}

    db = config["configurable"]["db"]
    user_id = config["configurable"]["user_id"]
    invoice_repo = InvoiceRepository(db)
    audit_repo = AuditRepository(db)

    invoice_service = InvoiceCreationService(invoice_repo)
    audit_service = AuditService(audit_repo)

    ext = state.extracted_invoice
    # Parse dates from iso strings
    from datetime import date

    inv_date = date.fromisoformat(ext["invoice_date"])
    due_date = date.fromisoformat(ext["due_date"])

    invoice = await invoice_service.create_invoice(
        invoice_number=state.normalized_invoice_number,
        customer_id=state.customer_id,
        invoice_date=inv_date,
        due_date=due_date,
        currency=ext["currency"],
        subtotal_amount=ext["subtotal_amount"],
        tax_amount=ext["tax_amount"],
        total_amount=ext["total_amount"],
        batch_id=state.batch_id,
    )

    await audit_service.log_action(
        action="INVOICE_CREATED",
        entity_type="Invoice",
        entity_id=invoice.id,
        user_id=user_id,
        metadata={
            "invoice_number": invoice.invoice_number,
            "total_amount": invoice.total_amount,
        },
    )

    return {"invoice_id": invoice.id}


async def invoice_item_creation_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Creates the optional InvoiceItem line-item database records."""
    if state.review_required or not state.invoice_id or not state.extracted_invoice:
        return {}

    db = config["configurable"]["db"]
    invoice_repo = InvoiceRepository(db)
    item_service = InvoiceItemService(invoice_repo)

    items = state.extracted_invoice.get("invoice_items", [])
    await item_service.create_items(state.invoice_id, items)
    return {}


async def review_queue_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Creates a review queue record for failed invoices."""
    if not state.review_required:
        return {}

    db = config["configurable"]["db"]
    user_id = config["configurable"]["user_id"]
    review_repo = ReviewRepository(db)
    audit_repo = AuditRepository(db)

    review_service = ReviewService(review_repo)
    audit_service = AuditService(audit_repo)

    review_item = await review_service.create_review_item(
        batch_id=state.batch_id,
        invoice_id=state.invoice_id,  # Nullable
        review_reason=state.review_reason or "VALIDATION_FAILED",
    )

    await audit_service.log_action(
        action="REVIEW_CREATED",
        entity_type="ReviewQueue",
        entity_id=review_item.id,
        user_id=user_id,
        metadata={"review_reason": review_item.review_reason},
    )
    return {}


async def audit_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Placeholder node to represent workflow sync point before completion."""
    return {}


async def batch_update_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Updates the batch counter, single file status and logs extraction results."""
    db = config["configurable"]["db"]
    file_id = config["configurable"]["file_id"]

    batch_repo = BatchRepository(db)
    batch = await batch_repo.get_by_id(state.batch_id)
    if not batch:
        return {}

    batch.processed_files += 1

    if state.review_required:
        batch.failed_count += 1
        await batch_repo.update_batch_file_status(
            file_id=file_id, status="FAILED", error_message=state.review_reason
        )
    else:
        batch.success_count += 1
        await batch_repo.update_batch_file_status(file_id=file_id, status="IMPORTED")
    await batch_repo.update_batch(batch)

    # Store extraction results
    raw_text = state.raw_text or ""
    extracted_json = state.extracted_invoice or {}

    # Calculate simple confidence if none (just as metadata)
    confidence = 100.0 if not state.review_required else 0.0

    await batch_repo.create_extraction_result(
        batch_id=state.batch_id,
        invoice_id=state.invoice_id,  # Nullable
        raw_text=raw_text,
        extracted_json=extracted_json,
        confidence=confidence,
        processing_time_ms=100,  # Simulated timing
    )
    return {}


# --- ROUTING FUNCTIONS ---


def route_after_validation(
    state: InvoiceUploadState,
) -> Literal["duplicate_detection", "review_queue_node"]:
    if state.validation_passed:
        return "duplicate_detection"
    return "review_queue_node"


def route_after_duplicate_check(
    state: InvoiceUploadState,
) -> Literal["customer_resolution", "review_queue_node"]:
    if not state.duplicate_found:
        return "customer_resolution"
    return "review_queue_node"


def route_pdf_check(
    state: InvoiceUploadState,
) -> Literal["ai_extraction", "review_queue_node"]:
    if state.review_required:
        return "review_queue_node"
    return "ai_extraction"


def route_ai_check(
    state: InvoiceUploadState,
) -> Literal["normalization", "review_queue_node"]:
    if state.review_required:
        return "review_queue_node"
    return "normalization"


# --- BUILD STATE GRAPH ---


def create_agent_graph() -> StateGraph:
    workflow = StateGraph(InvoiceUploadState)

    # Nodes
    workflow.add_node("pdf_extraction", pdf_extraction_node)
    workflow.add_node("ai_extraction", ai_extraction_node)
    workflow.add_node("normalization", normalization_node)
    workflow.add_node("validation", validation_node)
    workflow.add_node("duplicate_detection", duplicate_detection_node)
    workflow.add_node("customer_resolution", customer_resolution_node)
    workflow.add_node("invoice_creation", invoice_creation_node)
    workflow.add_node("invoice_item_creation", invoice_item_creation_node)
    workflow.add_node("review_queue_node", review_queue_node)
    workflow.add_node("audit", audit_node)
    workflow.add_node("batch_update", batch_update_node)

    # Entry point
    workflow.set_entry_point("pdf_extraction")

    # Conditional Edges
    workflow.add_conditional_edges(
        "pdf_extraction",
        route_pdf_check,
        {"ai_extraction": "ai_extraction", "review_queue_node": "review_queue_node"},
    )
    workflow.add_conditional_edges(
        "ai_extraction",
        route_ai_check,
        {"normalization": "normalization", "review_queue_node": "review_queue_node"},
    )
    workflow.add_edge("normalization", "validation")
    workflow.add_conditional_edges(
        "validation",
        route_after_validation,
        {
            "duplicate_detection": "duplicate_detection",
            "review_queue_node": "review_queue_node",
        },
    )
    workflow.add_conditional_edges(
        "duplicate_detection",
        route_after_duplicate_check,
        {
            "customer_resolution": "customer_resolution",
            "review_queue_node": "review_queue_node",
        },
    )
    workflow.add_edge("customer_resolution", "invoice_creation")
    workflow.add_edge("invoice_creation", "invoice_item_creation")
    workflow.add_edge("invoice_item_creation", "audit")

    workflow.add_edge("review_queue_node", "audit")
    workflow.add_edge("audit", "batch_update")
    workflow.add_edge("batch_update", END)

    return workflow.compile()


# Compile the graph ready to run
agent_graph = create_agent_graph()
