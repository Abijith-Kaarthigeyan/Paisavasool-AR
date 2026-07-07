import shutil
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
    ocr.extract.side_effect = RuntimeError("Tesseract not found")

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

    call_count = 0

    def _ocr_side_effect(_img, **kwargs):
        nonlocal call_count
        call_count += 1
        return f"Page {call_count} text"

    mock_image = MagicMock()
    mock_image.__enter__ = MagicMock(return_value=mock_image)
    mock_image.__exit__ = MagicMock(return_value=False)

    with (
        patch(
            "src.core.extractors.ocr_extractor.Image.open",
            return_value=mock_image,
        ),
        patch(
            "src.core.extractors.ocr_extractor.pytesseract.image_to_string",
            side_effect=_ocr_side_effect,
        ) as mock_ocr,
    ):
        extractor = OCRExtractor(converter=converter)
        result = extractor.extract(b"multipage pdf")

    assert result == "Page 1 text\nPage 2 text\nPage 3 text"
    assert mock_ocr.call_count == 3


def test_temp_directory_cleaned_up():
    """TemporaryDirectory is used and cleaned up after OCR extraction."""
    converter = MagicMock()
    converter.convert.return_value = iter([])

    mock_temp_dir = MagicMock()
    mock_temp_dir.__enter__ = MagicMock(return_value="/tmp/ocr_test")
    mock_temp_dir.__exit__ = MagicMock(return_value=False)

    with patch(
        "src.core.extractors.ocr_extractor.tempfile.TemporaryDirectory",
        return_value=mock_temp_dir,
    ) as mock_temp_cls:
        extractor = OCRExtractor(converter=converter)
        result = extractor.extract(b"pdf bytes")

    assert result == ""
    mock_temp_cls.assert_called_once()
    mock_temp_dir.__enter__.assert_called_once()
    mock_temp_dir.__exit__.assert_called_once()


@pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract not installed")
def test_tesseract_extracts_scanned_pdf():
    pdf_bytes = Path("tests/fixtures/scanned_test.pdf").read_bytes()
    text = OCRExtractor().extract(pdf_bytes)
    assert len(text.strip()) >= 10
