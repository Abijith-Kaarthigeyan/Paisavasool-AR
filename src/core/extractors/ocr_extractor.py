import tempfile
from pathlib import Path
from typing import Any

import cv2
from paddleocr import PaddleOCR

from src.core.extractors.pdf_to_image_converter import PDFToImageConverter
from src.observability.logging.logger import logger

_ocr_engine: PaddleOCR | None = None


def _get_ocr_engine() -> PaddleOCR:
    global _ocr_engine
    if _ocr_engine is None:
        _ocr_engine = PaddleOCR(
            lang="en",
            use_textline_orientation=True,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            device="cpu",
            enable_mkldnn=False,
        )
    return _ocr_engine


def _extract_lines_from_result(result: Any) -> list[str]:
    if hasattr(result, "json"):
        payload = result.json
    elif isinstance(result, dict):
        payload = result
    else:
        return []

    res = payload.get("res", payload) if isinstance(payload, dict) else {}
    rec_texts = res.get("rec_texts")
    if isinstance(rec_texts, list):
        return [
            text.strip() for text in rec_texts if isinstance(text, str) and text.strip()
        ]

    return []


class OCRExtractor:
    def __init__(self, converter: PDFToImageConverter | None = None) -> None:
        self._converter = converter or PDFToImageConverter()

    def extract(self, pdf_bytes: bytes) -> str:
        page_texts: list[str] = []
        ocr = _get_ocr_engine()

        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            for _page_index, image_path in self._converter.convert(
                pdf_bytes, output_dir
            ):
                page_text = self._ocr_page(ocr, image_path)
                if page_text:
                    page_texts.append(page_text)

        return "\n".join(page_texts).strip()

    @staticmethod
    def _ocr_page(ocr: PaddleOCR, image_path: Path) -> str:
        img = cv2.imread(str(image_path))
        if img is None:
            logger.warning("Failed to read image for OCR: %s", image_path)
            return ""

        result = ocr.predict(img)
        if not result:
            return ""

        lines: list[str] = []
        for item in result:
            lines.extend(_extract_lines_from_result(item))

        return "\n".join(lines)
