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

    with patch(
        "src.core.services.document_classification_agent.settings"
    ) as mock_settings:
        mock_settings.OPENROUTER_API_KEY = "sk-or-v1-testkey"
        mock_settings.GEMINI_API_KEY = "gemini-key"
        mock_settings.GEMINI_MODEL_NAME = "gemini-2.5-flash"

        agent = DocumentClassificationAgent()
        with pytest.raises(ValueError, match="all LLM engines unavailable"):
            await agent.classify(file_name="doc.pdf", raw_text="some text")
