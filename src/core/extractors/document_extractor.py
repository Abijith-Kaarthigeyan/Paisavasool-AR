from src.core.exceptions.business_exceptions import ExtractionFailedException
from src.core.extractors.native_pdf_extractor import NativePDFExtractor
from src.core.extractors.ocr_extractor import OCRExtractor
from src.observability.logging.logger import logger

_MIN_MEANINGFUL_TEXT_LENGTH = 10


class DocumentExtractor:
    def __init__(
        self,
        native: NativePDFExtractor | None = None,
        ocr: OCRExtractor | None = None,
    ) -> None:
        self._native = native or NativePDFExtractor()
        self._ocr = ocr or OCRExtractor()

    def extract(self, pdf_bytes: bytes) -> str:
        text = ""
        try:
            text = self._native.extract(pdf_bytes)
        except ExtractionFailedException as e:
            logger.warning(
                "Native PDF extraction failed, attempting OCR fallback: %s", e
            )

        if text and len(text.strip()) >= _MIN_MEANINGFUL_TEXT_LENGTH:
            logger.info("PDF text extracted via native PDF parser")
            return text

        logger.info(
            "Insufficient native text (%d chars), attempting OCR fallback",
            len(text.strip()),
        )
        try:
            ocr_text = self._ocr.extract(pdf_bytes)
            if ocr_text and len(ocr_text.strip()) >= _MIN_MEANINGFUL_TEXT_LENGTH:
                logger.info("PDF text extracted via OCR fallback")
                return ocr_text
        except Exception as e:
            logger.exception("OCR fallback failed: %s", e)
            raise ExtractionFailedException(f"OCR extraction failed: {e}") from e

        raise ExtractionFailedException("Failed to extract meaningful text from PDF.")
