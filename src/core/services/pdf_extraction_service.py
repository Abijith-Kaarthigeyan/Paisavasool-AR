from src.core.extractors.document_extractor import DocumentExtractor

_document_extractor = DocumentExtractor()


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
        return _document_extractor.extract(pdf_bytes)
