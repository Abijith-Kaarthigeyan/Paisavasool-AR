from collections.abc import Iterator
from pathlib import Path

import fitz

from src.observability.logging.logger import logger

_RENDER_MATRIX = fitz.Matrix(2, 2)


class PDFToImageConverter:
    def convert(self, pdf_bytes: bytes, output_dir: Path) -> Iterator[tuple[int, Path]]:
        """Render each PDF page to a PNG file in output_dir, in page order."""
        try:
            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        except Exception as e:
            logger.error("Failed to convert PDF to images: %s", str(e))
            raise

        try:
            for page_index in range(len(doc)):
                page = doc[page_index]
                image_path = output_dir / f"page_{page_index}.png"
                pixmap = page.get_pixmap(matrix=_RENDER_MATRIX)
                pixmap.save(str(image_path))
                yield page_index, image_path
        finally:
            doc.close()
