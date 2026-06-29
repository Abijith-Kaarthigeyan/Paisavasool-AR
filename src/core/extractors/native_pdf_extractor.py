import io

import pdfplumber

from src.core.exceptions.business_exceptions import ExtractionFailedException
from src.observability.logging.logger import logger


class NativePDFExtractor:
    def extract(self, pdf_bytes: bytes) -> str:
        try:
            with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
                text_pages = []
                for _idx, page in enumerate(pdf.pages):
                    page_text = page.extract_text()
                    if page_text:
                        text_pages.append(page_text)

                return "\n".join(text_pages).strip()
        except Exception as e:
            logger.error("Failed to parse PDF: %s", str(e))
            raise ExtractionFailedException(
                f"Failed to extract text from PDF: {str(e)}"
            ) from e
