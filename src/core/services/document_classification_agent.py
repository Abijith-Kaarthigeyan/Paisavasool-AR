import pathlib
import re

from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI

from src.config.settings import settings
from src.core.llm.groq_keys import iter_groq_api_keys
from src.observability.logging.logger import logger
from src.schemas.document_upload import DocumentClassificationSchema

PROMPTS_DIR = (
    pathlib.Path(__file__).parent.parent.parent / "control" / "agents" / "prompts"
)

_INVOICE_HINTS = re.compile(
    r"INV[-\s]?\d+|invoice\s*(#|no\.?|number)|bill\s*to|sold\s*to|"
    r"amount\s*due|subtotal|line\s*item|qty|quantity\s*×|gst|tax\s*amount|due\s*date",
    re.IGNORECASE,
)
_PAYMENT_HINTS = re.compile(
    r"UTR|NEFT|RTGS|IMPS|remittance|amount\s*(paid|received|credited)|"
    r"payment\s*(confirmation|receipt|advice)|bank\s*statement|wire\s*transfer|"
    r"transaction\s*id|ref(?:erence)?\s*(no|number|#)",
    re.IGNORECASE,
)
_PO_HINTS = re.compile(
    r"purchase\s*order|p\.?\s*o\.?\s*(#|no\.?|number)|po[-\s]?\d+|"
    r"buyer'?s?\s*order|order\s*date|ship\s*to|deliver\s*to|"
    r"vendor|supplier|qty|quantity|unit\s*price",
    re.IGNORECASE,
)
_GRN_HINTS = re.compile(
    r"goods\s*receipt|grn[-\s]?\d+|delivery\s*note|challan|"
    r"received\s*qty|quantity\s*received|warehouse\s*receipt|"
    r"material\s*receipt|gr\s*note",
    re.IGNORECASE,
)


def _build_heuristic_hints(file_name: str, raw_text: str) -> str:
    """Builds lightweight regex-based hints to enrich the LLM prompt."""
    combined = f"{file_name}\n{raw_text}"
    hints: list[str] = []

    if _INVOICE_HINTS.search(combined):
        hints.append(
            "Regex signals suggest INVOICE (invoice number, line items, or billing terms)."
        )
    if _PAYMENT_HINTS.search(combined):
        hints.append(
            "Regex signals suggest PAYMENT (UTR/NEFT/remittance or payment confirmation language)."
        )
    if _PO_HINTS.search(combined):
        hints.append(
            "Regex signals suggest PURCHASE_ORDER (PO number, buyer order, or vendor line items)."
        )
    if _GRN_HINTS.search(combined):
        hints.append(
            "Regex signals suggest GRN (goods receipt, delivery note, or received quantities)."
        )
    if not raw_text.strip():
        hints.append("Extracted text is empty — classification may be unreliable.")
    if re.search(r"invoice", file_name, re.IGNORECASE):
        hints.append(f"Filename '{file_name}' contains 'invoice'.")
    if re.search(r"payment|utr|remittance|receipt", file_name, re.IGNORECASE):
        hints.append(f"Filename '{file_name}' suggests a payment document.")
    if re.search(
        r"purchase[\s_-]?order|^po[-_\s]?\d|po\.pdf", file_name, re.IGNORECASE
    ):
        hints.append(f"Filename '{file_name}' suggests a purchase order document.")
    if re.search(
        r"grn[-_\s]?\d|goods[\s_-]?receipt|delivery[\s_-]?note|challan",
        file_name,
        re.IGNORECASE,
    ):
        hints.append(f"Filename '{file_name}' suggests a goods receipt note.")

    return "\n".join(hints) if hints else "No strong heuristic signals detected."


class DocumentClassificationAgent:
    """Classifies uploaded PDF documents into INVOICE, PAYMENT, PURCHASE_ORDER, GRN, or UNKNOWN.

    Mirrors EmailIntakeClassificationAgent with OpenRouter fallback chain,
    direct Gemini, and Groq (primary key, then Groq API 2 key).
    """

    def __init__(self) -> None:
        prompt_path = PROMPTS_DIR / "document_classification_prompt.txt"
        with open(prompt_path, encoding="utf-8") as f:
            self.system_prompt_template = f.read()

    async def classify(
        self, *, file_name: str, raw_text: str
    ) -> DocumentClassificationSchema:
        """Classifies a document from its filename and extracted text.

        Args:
            file_name: Original PDF filename.
            raw_text: Plain text extracted from the PDF.

        Returns:
            Parsed DocumentClassificationSchema from the LLM.

        Raises:
            ValueError: If all LLM endpoints fail or are unconfigured.
        """
        heuristic_hints = _build_heuristic_hints(file_name, raw_text)
        prompt_vars = {
            "file_name": file_name,
            "raw_text": raw_text or "(no extractable text)",
            "heuristic_hints": heuristic_hints,
        }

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
                        "Attempting document classification with OpenRouter model: %s",
                        model,
                    )
                    llm = ChatOpenAI(
                        openai_api_base="https://openrouter.ai/api/v1",
                        openai_api_key=openrouter_key.strip(),
                        model=model,
                        max_tokens=800,
                        temperature=0.0,
                    )
                    structured_llm = llm.with_structured_output(
                        DocumentClassificationSchema
                    )
                    prompt = ChatPromptTemplate.from_template(
                        self.system_prompt_template
                    )
                    chain = prompt | structured_llm

                    result = await chain.ainvoke(prompt_vars)
                    if result:
                        logger.info(
                            "OpenRouter document classification succeeded with model: %s",
                            model,
                        )
                        return result
                except Exception as e:
                    logger.warning(
                        "OpenRouter document classification failed with model %s: %s",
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
                    "Attempting direct Gemini API fallback for document classification: %s",
                    settings.GEMINI_MODEL_NAME,
                )
                llm = ChatGoogleGenerativeAI(
                    google_api_key=direct_gemini_key.strip(),
                    model=settings.GEMINI_MODEL_NAME,
                    temperature=0.0,
                )
                structured_llm = llm.with_structured_output(
                    DocumentClassificationSchema
                )
                prompt = ChatPromptTemplate.from_template(self.system_prompt_template)
                chain = prompt | structured_llm

                result = await chain.ainvoke(prompt_vars)
                if result:
                    logger.info(
                        "Direct Gemini API document classification fallback succeeded."
                    )
                    return result
            except Exception as e:
                logger.error(
                    "Direct Gemini API document classification fallback failed: %s",
                    str(e),
                )

        for groq_label, groq_key in iter_groq_api_keys():
            try:
                logger.info(
                    "Attempting %s fallback for document classification: %s",
                    groq_label,
                    settings.GROQ_MODEL_NAME,
                )
                llm = ChatOpenAI(
                    openai_api_base="https://api.groq.com/openai/v1",
                    openai_api_key=groq_key,
                    model=settings.GROQ_MODEL_NAME,
                    max_tokens=800,
                    temperature=0.0,
                )
                structured_llm = llm.with_structured_output(
                    DocumentClassificationSchema, method="function_calling"
                )
                prompt = ChatPromptTemplate.from_template(self.system_prompt_template)
                chain = prompt | structured_llm

                result = await chain.ainvoke(prompt_vars)
                if result:
                    logger.info(
                        "%s document classification fallback succeeded.", groq_label
                    )
                    return result
            except Exception as e:
                logger.error(
                    "%s document classification fallback failed: %s",
                    groq_label,
                    str(e),
                )

        logger.error(
            "No valid LLM configurations succeeded for document classification."
        )
        raise ValueError(
            "Document classification agent failed: all LLM engines unavailable."
        )
