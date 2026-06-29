from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.core.exceptions.business_exceptions import ExtractionFailedException
from src.core.extractors.document_extractor import DocumentExtractor
from src.core.extractors.ocr_extractor import OCRExtractor


def test_native_success_skips_ocr():
    """Sufficient native text; OCRExtractor.extract is never called."""
    native = MagicMock()
    native.extract.return_value = "PAYMENT CONFIRMATION INV-1001 AMOUNT 500"

    ocr = MagicMock()

    extractor = DocumentExtractor(native=native, ocr=ocr)
    result = extractor.extract(b"pdf bytes")

    assert result == "PAYMENT CONFIRMATION INV-1001 AMOUNT 500"
    native.extract.assert_called_once_with(b"pdf bytes")
    ocr.extract.assert_not_called()


def test_fallback_when_native_empty():
    """Native returns empty string; OCR provides the final text."""
    native = MagicMock()
    native.extract.return_value = ""

    ocr = MagicMock()
    ocr.extract.return_value = "Scanned payment receipt text here"

    extractor = DocumentExtractor(native=native, ocr=ocr)
    result = extractor.extract(b"scanned pdf")

    assert result == "Scanned payment receipt text here"
    ocr.extract.assert_called_once_with(b"scanned pdf")


def test_fallback_when_native_insufficient():
    """Native returns fewer than 10 chars; OCR is used."""
    native = MagicMock()
    native.extract.return_value = "abc"

    ocr = MagicMock()
    ocr.extract.return_value = "Sufficient OCR extracted text"

    extractor = DocumentExtractor(native=native, ocr=ocr)
    result = extractor.extract(b"pdf bytes")

    assert result == "Sufficient OCR extracted text"
    ocr.extract.assert_called_once_with(b"pdf bytes")


def test_fallback_when_native_raises():
    """Native raises ExtractionFailedException; OCR succeeds."""
    native = MagicMock()
    native.extract.side_effect = ExtractionFailedException("Failed to parse PDF")

    ocr = MagicMock()
    ocr.extract.return_value = "OCR recovered text from malformed PDF"

    extractor = DocumentExtractor(native=native, ocr=ocr)
    result = extractor.extract(b"malformed pdf")

    assert result == "OCR recovered text from malformed PDF"
    ocr.extract.assert_called_once_with(b"malformed pdf")


def test_ocr_failure_raises_extraction_exception():
    """Both native and OCR paths fail; ExtractionFailedException is raised."""
    native = MagicMock()
    native.extract.return_value = ""

    ocr = MagicMock()
    ocr.extract.side_effect = RuntimeError("PaddleOCR model load failed")

    extractor = DocumentExtractor(native=native, ocr=ocr)

    with pytest.raises(ExtractionFailedException, match="OCR extraction failed"):
        extractor.extract(b"unreadable pdf")


def test_both_paths_return_insufficient_text_raises():
    """Native and OCR both return text below the minimum length threshold."""
    native = MagicMock()
    native.extract.return_value = "short"

    ocr = MagicMock()
    ocr.extract.return_value = "tiny"

    extractor = DocumentExtractor(native=native, ocr=ocr)

    with pytest.raises(
        ExtractionFailedException, match="Failed to extract meaningful text"
    ):
        extractor.extract(b"pdf bytes")


def test_multipage_ocr_preserves_order():
    """Converter yields 3 pages; OCR results are concatenated in order."""
    converter = MagicMock()

    def _convert(_pdf_bytes: bytes, _output_dir: Path):
        for idx in range(3):
            yield idx, Path(f"/tmp/page_{idx}.png")

    converter.convert.side_effect = _convert

    mock_ocr_engine = MagicMock()

    def _ocr_side_effect(_img, **kwargs):
        _ocr_side_effect.calls += 1
        page_num = _ocr_side_effect.calls

        class MockResult:
            json = {"res": {"rec_texts": [f"Page {page_num} text"]}}

        return [MockResult()]

    _ocr_side_effect.calls = 0
    mock_ocr_engine.predict.side_effect = _ocr_side_effect

    with (
        patch(
            "src.core.extractors.ocr_extractor._get_ocr_engine",
            return_value=mock_ocr_engine,
        ),
        patch("src.core.extractors.ocr_extractor.cv2.imread", return_value=MagicMock()),
    ):
        extractor = OCRExtractor(converter=converter)
        result = extractor.extract(b"multipage pdf")

    assert result == "Page 1 text\nPage 2 text\nPage 3 text"
    assert mock_ocr_engine.predict.call_count == 3


def test_temp_directory_cleaned_up():
    """TemporaryDirectory is used and cleaned up after OCR extraction."""
    converter = MagicMock()
    converter.convert.return_value = iter([])

    mock_ocr_engine = MagicMock()

    mock_temp_dir = MagicMock()
    mock_temp_dir.__enter__ = MagicMock(return_value="/tmp/ocr_test")
    mock_temp_dir.__exit__ = MagicMock(return_value=False)

    with (
        patch(
            "src.core.extractors.ocr_extractor._get_ocr_engine",
            return_value=mock_ocr_engine,
        ),
        patch(
            "src.core.extractors.ocr_extractor.tempfile.TemporaryDirectory",
            return_value=mock_temp_dir,
        ) as mock_temp_cls,
    ):
        extractor = OCRExtractor(converter=converter)
        result = extractor.extract(b"pdf bytes")

    assert result == ""
    mock_temp_cls.assert_called_once()
    mock_temp_dir.__enter__.assert_called_once()
    mock_temp_dir.__exit__.assert_called_once()
