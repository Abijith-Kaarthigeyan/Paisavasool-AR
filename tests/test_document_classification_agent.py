from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from langchain_core.runnables import RunnableLambda

from src.core.services.document_classification_agent import (
    DocumentClassificationAgent,
    _build_heuristic_hints,
)
from src.schemas.document_upload import DocumentClassificationSchema


def make_fake_runnable(response: Any = None, raise_err: bool = False) -> RunnableLambda:
    async def fake_func(*args: Any, **kwargs: Any) -> Any:
        if raise_err:
            raise RuntimeError("Fake LLM Error")
        return response

    return RunnableLambda(fake_func)


def test_build_heuristic_hints_invoice_signals() -> None:
    hints = _build_heuristic_hints(
        "invoice_2799.pdf",
        "INV-2799\nBill To: Acme Corp\nSubtotal: 1000.00",
    )
    assert "INVOICE" in hints
    assert "invoice" in hints.lower()


def test_build_heuristic_hints_payment_signals() -> None:
    hints = _build_heuristic_hints(
        "payment_utr.pdf",
        "UTR: ABC123456\nAmount credited to account",
    )
    assert "PAYMENT" in hints
    assert "utr" in hints.lower() or "payment" in hints.lower()


def test_build_heuristic_hints_purchase_order_signals() -> None:
    hints = _build_heuristic_hints(
        "po_4521.pdf",
        "Purchase Order PO-4521\nShip To: Acme Corp\nQty Unit Price",
    )
    assert "PURCHASE_ORDER" in hints
    assert "purchase" in hints.lower() or "po" in hints.lower()


def test_build_heuristic_hints_grn_signals() -> None:
    hints = _build_heuristic_hints(
        "grn_1001.pdf",
        "Goods Receipt Note GRN-1001\nQuantity received: 10\nPO-4521",
    )
    assert "GRN" in hints
    assert "grn" in hints.lower() or "receipt" in hints.lower()


def test_build_heuristic_hints_empty_text() -> None:
    hints = _build_heuristic_hints("doc.pdf", "   ")
    assert "empty" in hints.lower()


@pytest.mark.asyncio
@patch("src.core.services.document_classification_agent.ChatOpenAI")
async def test_document_classification_agent_openrouter_success(
    mock_chat_openai: MagicMock,
) -> None:
    fake_runnable = make_fake_runnable(
        response=DocumentClassificationSchema(
            document_type="INVOICE",
            confidence=92.0,
            reasoning=["line items and amount due detected"],
        )
    )
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = fake_runnable
    mock_chat_openai.return_value = mock_llm

    with patch(
        "src.core.services.document_classification_agent.settings"
    ) as mock_settings:
        mock_settings.OPENROUTER_API_KEY = "sk-or-v1-testkey"
        mock_settings.GEMINI_API_KEY = "gemini-key"
        mock_settings.GEMINI_MODEL_NAME = "gemini-2.5-flash"

        agent = DocumentClassificationAgent()
        result = await agent.classify(
            file_name="invoice_1001.pdf",
            raw_text="INV-1001\nAmount Due: 500.00",
        )

        assert result.document_type == "INVOICE"
        assert result.confidence == 92.0
        assert "line items" in result.reasoning[0]
        mock_chat_openai.assert_called_once()


@pytest.mark.asyncio
@patch("src.core.services.document_classification_agent.ChatGoogleGenerativeAI")
@patch("src.core.services.document_classification_agent.ChatOpenAI")
async def test_document_classification_agent_gemini_fallback(
    mock_chat_openai: MagicMock,
    mock_chat_gemini: MagicMock,
) -> None:
    fake_runnable_or = make_fake_runnable(raise_err=True)
    mock_llm_or = MagicMock()
    mock_llm_or.with_structured_output.return_value = fake_runnable_or
    mock_chat_openai.return_value = mock_llm_or

    fake_runnable_gem = make_fake_runnable(
        response=DocumentClassificationSchema(
            document_type="PAYMENT",
            confidence=95.0,
            reasoning=["UTR reference found"],
        )
    )
    mock_llm_gem = MagicMock()
    mock_llm_gem.with_structured_output.return_value = fake_runnable_gem
    mock_chat_gemini.return_value = mock_llm_gem

    with patch(
        "src.core.services.document_classification_agent.settings"
    ) as mock_settings:
        mock_settings.OPENROUTER_API_KEY = "sk-or-v1-testkey"
        mock_settings.GEMINI_API_KEY = "gemini-key"
        mock_settings.GEMINI_MODEL_NAME = "gemini-2.5-flash"

        agent = DocumentClassificationAgent()
        result = await agent.classify(
            file_name="remittance.pdf",
            raw_text="UTR ABC123\nAmount received",
        )

        assert result.document_type == "PAYMENT"
        assert result.confidence == 95.0
        assert mock_chat_openai.call_count == 3
        mock_chat_gemini.assert_called_once()


@pytest.mark.asyncio
@patch("src.core.services.document_classification_agent.ChatOpenAI")
@patch("src.core.services.document_classification_agent.ChatGoogleGenerativeAI")
async def test_document_classification_agent_groq_fallback(
    mock_chat_gemini: MagicMock,
    mock_chat_openai: MagicMock,
) -> None:
    fake_runnable_or = make_fake_runnable(raise_err=True)
    mock_llm_or = MagicMock()
    mock_llm_or.with_structured_output.return_value = fake_runnable_or
    mock_chat_openai.return_value = mock_llm_or

    fake_runnable_gem = make_fake_runnable(raise_err=True)
    mock_llm_gem = MagicMock()
    mock_llm_gem.with_structured_output.return_value = fake_runnable_gem
    mock_chat_gemini.return_value = mock_llm_gem

    fake_runnable_groq = make_fake_runnable(
        response=DocumentClassificationSchema(
            document_type="INVOICE",
            confidence=88.0,
            reasoning=["invoice number detected via groq"],
        )
    )
    mock_llm_groq = MagicMock()
    mock_llm_groq.with_structured_output.return_value = fake_runnable_groq

    def chat_openai_side_effect(**kwargs: Any) -> MagicMock:
        if kwargs.get("openai_api_base") == "https://api.groq.com/openai/v1":
            return mock_llm_groq
        return mock_llm_or

    mock_chat_openai.side_effect = chat_openai_side_effect

    with (
        patch(
            "src.core.services.document_classification_agent.settings"
        ) as mock_settings,
        patch(
            "src.core.services.document_classification_agent.iter_groq_api_keys",
            return_value=[("Groq API", "groq-key")],
        ),
    ):
        mock_settings.OPENROUTER_API_KEY = "sk-or-v1-testkey"
        mock_settings.GEMINI_API_KEY = "gemini-key"
        mock_settings.GEMINI_MODEL_NAME = "gemini-2.5-flash"
        mock_settings.GROQ_API_KEY = "groq-key"
        mock_settings.GROQ_MODEL_NAME = "llama-3.3-70b-versatile"

        agent = DocumentClassificationAgent()
        result = await agent.classify(
            file_name="invoice.pdf",
            raw_text="INV-2001\nAmount Due: 250.00",
        )

        assert result.document_type == "INVOICE"
        assert result.confidence == 88.0
        assert mock_chat_openai.call_count == 4
        mock_chat_gemini.assert_called_once()
        mock_chat_openai.assert_any_call(
            openai_api_base="https://api.groq.com/openai/v1",
            openai_api_key="groq-key",
            model="llama-3.3-70b-versatile",
            max_tokens=800,
            temperature=0.0,
        )


@pytest.mark.asyncio
@patch("src.core.services.document_classification_agent.ChatGoogleGenerativeAI")
@patch("src.core.services.document_classification_agent.ChatOpenAI")
async def test_document_classification_agent_all_engines_fail(
    mock_chat_openai: MagicMock,
    mock_chat_gemini: MagicMock,
) -> None:
    fake_runnable = make_fake_runnable(raise_err=True)
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = fake_runnable
    mock_chat_openai.return_value = mock_llm
    mock_chat_gemini.return_value = mock_llm

    with (
        patch(
            "src.core.services.document_classification_agent.settings"
        ) as mock_settings,
        patch(
            "src.core.services.document_classification_agent.iter_groq_api_keys",
            return_value=[("Groq API", "groq-key")],
        ),
    ):
        mock_settings.OPENROUTER_API_KEY = "sk-or-v1-testkey"
        mock_settings.GEMINI_API_KEY = "gemini-key"
        mock_settings.GEMINI_MODEL_NAME = "gemini-2.5-flash"
        mock_settings.GROQ_API_KEY = "groq-key"
        mock_settings.GROQ_MODEL_NAME = "llama-3.3-70b-versatile"

        agent = DocumentClassificationAgent()
        with pytest.raises(ValueError, match="all LLM engines unavailable"):
            await agent.classify(file_name="doc.pdf", raw_text="some text")

        assert mock_chat_openai.call_count == 4
        mock_chat_gemini.assert_called_once()
