import tempfile
from pathlib import Path

import pytesseract
from PIL import Image

from src.core.extractors.pdf_to_image_converter import PDFToImageConverter
from src.observability.logging.logger import logger


class OCRExtractor:
    def __init__(self, converter: PDFToImageConverter | None = None) -> None:
        self._converter = converter or PDFToImageConverter()

    def extract(self, pdf_bytes: bytes) -> str:
        page_texts: list[str] = []

        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            for _page_index, image_path in self._converter.convert(
                pdf_bytes, output_dir
            ):
                page_text = self._ocr_page(image_path)
                if page_text:
                    page_texts.append(page_text)

        return "\n".join(page_texts).strip()

    @staticmethod
    def _ocr_page(image_path: Path) -> str:
        try:
            with Image.open(image_path) as img:
                return pytesseract.image_to_string(img, lang="eng").strip()
        except Exception as e:
            logger.warning("Failed OCR on %s: %s", image_path, e)
            return ""
