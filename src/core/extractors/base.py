from typing import Protocol


class DocumentExtractor(Protocol):
    def extract(self, pdf_bytes: bytes) -> str:
        """Extract plain text from a PDF document."""
        ...
