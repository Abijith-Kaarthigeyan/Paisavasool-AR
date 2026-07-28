import contextlib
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
from src.core.exceptions.business_exceptions import (
    ValidationException,
)
from src.core.llm.groq_keys import iter_groq_api_keys
from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.customer_resolution_service import CustomerResolutionService
from src.core.services.duplicate_detection_service import DuplicateDetectionService
from src.core.services.gmail_send_service import GmailSendService
from src.core.services.invoice_creation_service import InvoiceCreationService
from src.core.services.invoice_item_service import InvoiceItemService
from src.core.services.normalization_service import NormalizationService
from src.core.services.pdf_extraction_service import PDFExtractionService
from src.core.services.po_link_service import PoLinkService
from src.core.services.reminder_service import ReminderService
from src.core.services.review_service import ReviewService
from src.core.services.validation_service import ValidationService
from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.batch_repository import BatchRepository
from src.data.repositories.collection_activity_repository import (
    CollectionActivityRepository,
)
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.customer_repository import CustomerRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository
from src.data.repositories.reminder_history_repository import ReminderHistoryRepository
from src.data.repositories.reminder_template_repository import (
    ReminderTemplateRepository,
)
from src.data.repositories.review_repository import ReviewRepository
from src.data.repositories.user_repository import UserRepository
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
    existing_invoice_id: UUID | None = None
    review_item_id: UUID | None = None
    review_required: bool = False
    review_reason: str | None = None
    batch_status: str = "PROCESSING"


PROMPTS_DIR = pathlib.Path(__file__).parent / "prompts"


def load_prompt(filename: str) -> str:
    """Loads a prompt template from the prompts subdirectory."""
    with open(PROMPTS_DIR / filename, encoding="utf-8") as f:
        return f.read()


EXTRACTION_PROMPT = load_prompt("invoice_extraction_prompt.txt")


def get_fallback_extraction(text: str) -> dict[str, Any]:
    """Fallback parser to mock or regex-parse invoice fields if LLM is unavailable or offline."""
    logger.info("Running regex/fallback invoice parser")
    import re

    # 1. Invoice Number Extraction (only alphanumeric and dash/slash characters, staying on the same line)
    inv_num_match = re_find(
        r"(?i)Invoice[^\S\r\n]*(?:No|Number|#)?:?[^\S\r\n]*([a-zA-Z0-9-/]+)", text
    )

    # 2. Customer Name Extraction (staying on the same line)
    cust_match = None
    cust_candidate = re_find(
        r"(?i)(?:company|customer|client)[^\S\r\n]+name[^\S\r\n]*:[^\S\r\n]*([^\n\r]+)",
        text,
    ) or re_find(
        r"(?i)(?:billed|bill)[^\S\r\n]+to[^\S\r\n]*:[^\S\r\n]*([^\n\r]+)", text
    )
    if cust_candidate:
        cust_match = cust_candidate
    else:
        cust_lbl_candidate = re_find(
            r"(?i)Customer[^\S\r\n]*:[^\S\r\n]*([^\n\r]+)", text
        )
        if cust_lbl_candidate and "detail" not in cust_lbl_candidate.lower():
            cust_match = cust_lbl_candidate

    # 3. Dates Extraction (staying on the same line)
    inv_date_match = (
        re_find(
            r"(?i)(?:invoice|issue|bill|billing)[^\S\r\n]+date[^\S\r\n]*:[^\S\r\n]*([a-zA-Z0-9/ -]+)",
            text,
        )
        or re_find(
            r"(?i)date[^\S\r\n]+of[^\S\r\n]+issue[^\S\r\n]*:[^\S\r\n]*([a-zA-Z0-9/ -]+)",
            text,
        )
        or re_find(r"(?i)date[^\S\r\n]*:[^\S\r\n]*([a-zA-Z0-9/ -]+)", text)
    )
    due_date_match = re_find(
        r"(?i)due[^\S\r\n]+date[^\S\r\n]*:[^\S\r\n]*([a-zA-Z0-9/ -]+)", text
    ) or re_find(
        r"(?i)payment[^\S\r\n]+due[^\S\r\n]*:[^\S\r\n]*([a-zA-Z0-9/ -]+)", text
    )

    # 4. Currency Extraction
    currency_match = "INR"
    if re_find(r"(?i)Currency:?\s*([A-Z]{3})", text):
        currency_match = re_find(r"(?i)Currency:?\s*([A-Z]{3})", text)
    elif "USD" in text or "$" in text:
        currency_match = "USD"
    elif "EUR" in text or "€" in text:
        currency_match = "EUR"
    elif "GBP" in text or "£" in text:
        currency_match = "GBP"
    elif "GST" in text or "GSTIN" in text or "Rupees" in text:
        currency_match = "INR"

    # 5. Metadata/Contact Info Extraction
    email_match = re_find(
        r"(?i)Email:?\s*([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})", text
    )
    phone_match = re_find(r"(?i)Phone:?\s*([+0-9\s-]+)", text)
    address_match = re_find(r"(?i)Address:?\s*\n?([^\n\r]+)", text)

    # Helper function for parsing financial amounts from lines
    def parse_amount_by_keyword(
        keyword_pattern: str, text_content: str
    ) -> float | None:
        lines_list = text_content.splitlines()
        for line in lines_list:
            if re.search(keyword_pattern, line, re.IGNORECASE):
                # Extract number patterns (allowing commas and dots)
                matches = re.findall(r"[\d,]+\.?\d*", line)
                if matches:
                    cleaned_matches = []
                    for m in matches:
                        # Skip if it is immediately followed by a percent sign (e.g. 18%)
                        idx = line.find(m)
                        if (
                            idx != -1
                            and idx + len(m) < len(line)
                            and line[idx + len(m)] == "%"
                        ):
                            continue

                        clean_val = m.replace(",", "")
                        with contextlib.suppress(ValueError):
                            cleaned_matches.append(float(clean_val))
                    if cleaned_matches:
                        return cleaned_matches[-1]
        return None

    # Parse amounts
    total = parse_amount_by_keyword(
        r"(?i)\b(?:total|grand\s+total|amount\s+due)\b", text
    )
    tax = parse_amount_by_keyword(r"(?i)\b(?:tax|gst|vat)\b", text)
    subtotal = parse_amount_by_keyword(
        r"(?i)\b(?:subtotal|sub\s+total|net\s+amount)\b", text
    )

    total = total if total is not None else 0.0
    tax = tax if tax is not None else 0.0
    subtotal = subtotal if subtotal is not None else (total - tax)

    # Enforce mathematical integrity on fallback values
    if total == 0.0 and subtotal > 0.0:
        total = subtotal + tax
    elif subtotal == 0.0 and total > 0.0:
        subtotal = total - tax

    # 6. Line Items Extraction
    items = []
    lines = text.splitlines()
    for line in lines:
        line_clean = line.strip()
        if not line_clean:
            continue

        lower_line = line_clean.lower()
        skip_keywords = {
            "phone",
            "email",
            "address",
            "gstin",
            "invoice number",
            "issue date",
            "due date",
            "subtotal",
            "tax",
            "total amount",
            "tax invoice",
            "customer details",
            "company name",
            "product quantity amount",
            "description quantity",
            "unit price",
            "serial",
            "s.no",
            "date",
            "tel:",
            "fax:",
            "website",
            "authorized signatory",
            "page",
        }
        if any(k in lower_line for k in skip_keywords):
            continue

        # Try matching: [Description] [Quantity] [Unit Price] [Amount]
        # Allowing optional currency/symbol prefix
        item_match = re.match(
            r"^(.*?)\s+([\d,]+\.?\d*)\s+[a-zA-Z\$\u20A8\u20B9]*\s*([\d,]+\.?\d*)\s+[a-zA-Z\$\u20A8\u20B9]*\s*([\d,]+\.?\d*)$",
            line_clean,
        )
        if item_match:
            desc = item_match.group(1).strip()
            qty_str = item_match.group(2).replace(",", "")
            price_str = item_match.group(3).replace(",", "")
            amt_str = item_match.group(4).replace(",", "")

            try:
                qty = float(qty_str)
                price = float(price_str)
                amt = float(amt_str)

                if desc and qty > 0 and price > 0 and amt > 0:
                    items.append(
                        {
                            "description": desc,
                            "quantity": qty,
                            "unit_price": price,
                            "amount": amt,
                        }
                    )
            except ValueError:
                continue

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

    openrouter_key = settings.OPENROUTER_API_KEY
    direct_gemini_key = settings.GEMINI_API_KEY

    # 1. Try OpenRouter if configured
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
                    "Attempting invoice extraction with OpenRouter model: %s", model
                )
                llm = ChatOpenAI(
                    openai_api_base="https://openrouter.ai/api/v1",
                    openai_api_key=openrouter_key.strip(),
                    model=model,
                    max_tokens=1000,
                    temperature=0.0,
                )
                structured_llm = llm.with_structured_output(ExtractedInvoiceSchema)
                prompt = ChatPromptTemplate.from_template(EXTRACTION_PROMPT)
                chain = prompt | structured_llm

                result = await chain.ainvoke({"invoice_text": state.raw_text})
                extracted = result.model_dump()
                logger.info("OpenRouter extraction succeeded with model: %s", model)
                return {"extracted_invoice": extracted}
            except Exception as e:
                logger.warning(
                    "OpenRouter extraction failed with model %s: %s", model, str(e)
                )

    # 2. Fallback to direct Gemini API if configured
    if (
        direct_gemini_key
        and not direct_gemini_key.startswith("mock-")
        and direct_gemini_key.strip() != ""
    ):
        try:
            logger.info(
                "Attempting direct Gemini API fallback with model: %s",
                settings.GEMINI_MODEL_NAME,
            )
            llm = ChatGoogleGenerativeAI(
                google_api_key=direct_gemini_key.strip(),
                model=settings.GEMINI_MODEL_NAME,
                temperature=0.0,
            )
            structured_llm = llm.with_structured_output(ExtractedInvoiceSchema)
            prompt = ChatPromptTemplate.from_template(EXTRACTION_PROMPT)
            chain = prompt | structured_llm

            result = await chain.ainvoke({"invoice_text": state.raw_text})
            extracted = result.model_dump()
            logger.info("Direct Gemini API fallback extraction succeeded.")
            return {"extracted_invoice": extracted}
        except Exception as e:
            logger.error("Direct Gemini API fallback extraction failed: %s", str(e))

    # 3. Fallback to Groq (primary key, then Groq API 2 key)
    for groq_label, groq_key in iter_groq_api_keys():
        try:
            logger.info(
                "Attempting %s fallback with model: %s",
                groq_label,
                settings.GROQ_MODEL_NAME,
            )
            llm = ChatOpenAI(
                openai_api_base="https://api.groq.com/openai/v1",
                openai_api_key=groq_key,
                model=settings.GROQ_MODEL_NAME,
                max_tokens=1000,
                temperature=0.0,
            )
            structured_llm = llm.with_structured_output(
                ExtractedInvoiceSchema, method="function_calling"
            )
            prompt = ChatPromptTemplate.from_template(EXTRACTION_PROMPT)
            chain = prompt | structured_llm

            result = await chain.ainvoke({"invoice_text": state.raw_text})
            extracted = result.model_dump()
            logger.info("%s fallback extraction succeeded.", groq_label)
            return {"extracted_invoice": extracted}
        except Exception as e:
            logger.error("%s fallback extraction failed: %s", groq_label, str(e))

    # 4. Everything failed or no keys configured
    logger.error("No valid LLM configurations succeeded or keys are missing/mock.")
    return {"review_required": True, "review_reason": "LLM_UNAVAILABLE"}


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

    raw_po_number = updated_extracted.get("po_number")
    norm_po_number = NormalizationService.normalize_po_number(raw_po_number)
    updated_extracted["po_number"] = norm_po_number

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

    existing = await duplicate_detector.find_existing(state.normalized_invoice_number)
    if existing:
        return {
            "duplicate_found": True,
            "existing_invoice_id": existing.id,
            "review_required": True,
            "review_reason": "DUPLICATE_INVOICE",
        }
    return {"duplicate_found": False}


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


def _build_invoice_creation_service(db) -> InvoiceCreationService:
    """Wire invoice creation with immediate overdue collection-case bootstrap."""
    audit_service = AuditService(AuditRepository(db))
    activity_service = CollectionActivityService(CollectionActivityRepository(db))
    case_repo = CollectionCaseRepository(db)
    reminder_service = ReminderService(
        case_repo=case_repo,
        template_repo=ReminderTemplateRepository(db),
        history_repo=ReminderHistoryRepository(db),
        activity_service=activity_service,
        audit_service=audit_service,
        gmail_send_service=GmailSendService(),
    )
    case_service = CollectionCaseService(
        case_repo=case_repo,
        user_repo=UserRepository(db),
        activity_service=activity_service,
        reminder_service=reminder_service,
        audit_service=audit_service,
    )
    return InvoiceCreationService(
        invoice_repository=InvoiceRepository(db),
        collection_case_service=case_service,
        aging_snapshot_repository=AgingSnapshotRepository(db),
        po_link_service=PoLinkService(PurchaseOrderRepository(db)),
    )


async def invoice_creation_node(
    state: InvoiceUploadState, config: RunnableConfig
) -> dict[str, Any]:
    """Creates the Invoice database record in PENDING state.

    Also writes today's aging snapshot and creates a collection case immediately
    when the invoice is already overdue. Scheduler jobs continue unchanged.
    """
    if state.review_required or not state.customer_id or not state.extracted_invoice:
        return {}

    db = config["configurable"]["db"]
    user_id = config["configurable"]["user_id"]
    audit_repo = AuditRepository(db)

    invoice_service = _build_invoice_creation_service(db)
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
        po_number=ext.get("po_number"),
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
    file_id = config["configurable"]["file_id"]
    review_repo = ReviewRepository(db)
    audit_repo = AuditRepository(db)

    review_service = ReviewService(review_repo)
    audit_service = AuditService(audit_repo)

    invoice_id = state.invoice_id
    proposed_json = None
    if state.review_reason == "DUPLICATE_INVOICE":
        invoice_id = state.existing_invoice_id
        proposed_json = state.extracted_invoice

    review_item = await review_service.create_review_item(
        batch_id=state.batch_id,
        invoice_id=invoice_id,
        review_reason=state.review_reason or "VALIDATION_FAILED",
        batch_file_id=file_id,
        proposed_invoice_json=proposed_json,
    )

    await audit_service.log_action(
        action="REVIEW_CREATED",
        entity_type="ReviewQueue",
        entity_id=review_item.id,
        user_id=user_id,
        metadata={"review_reason": review_item.review_reason},
    )
    return {"review_item_id": review_item.id}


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

    import json

    if (
        state.review_required
        and state.review_reason == "DUPLICATE_INVOICE"
        and state.existing_invoice_id
    ):
        batch.pending_review_count += 1
        error_payload = {
            "reason": "DUPLICATE_INVOICE",
            "review_item_id": str(state.review_item_id)
            if state.review_item_id
            else None,
            "existing_invoice_id": str(state.existing_invoice_id),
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

    # Store extraction results
    raw_text = state.raw_text or ""
    extracted_json = state.extracted_invoice or {}

    # Calculate simple confidence if none (just as metadata)
    if state.review_reason == "DUPLICATE_INVOICE":
        confidence = 50.0
    else:
        confidence = 100.0 if not state.review_required else 0.0

    invoice_id_for_result = state.invoice_id
    if state.review_reason == "DUPLICATE_INVOICE":
        invoice_id_for_result = state.existing_invoice_id

    await batch_repo.create_extraction_result(
        batch_id=state.batch_id,
        invoice_id=invoice_id_for_result,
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
