import io

import pdfplumber

from src.core.exceptions.business_exceptions import ExtractionFailedException
from src.observability.logging.logger import logger


class PDFExtractionService:
    @staticmethod
    def extract_text(pdf_bytes: bytes) -> str:
        """Extracts plain text from a PDF document.

        Args:
            pdf_bytes: The raw PDF bytes.

        Returns:
            The extracted text as a string.

        Raises:
            ExtractionFailedException: If the PDF is malformed or text cannot be extracted.
        """
        try:
            with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
                text_pages = []
                for _idx, page in enumerate(pdf.pages):
                    page_text = page.extract_text()
                    if page_text:
                        text_pages.append(page_text)

                raw_text = "\n".join(text_pages).strip()
                if not raw_text:
                    logger.warning("PDF extraction returned empty text.")
                return raw_text
        except Exception as e:
            logger.error("Failed to parse PDF: %s", str(e))
            raise ExtractionFailedException(
                f"Failed to extract text from PDF: {str(e)}"
            ) from e
