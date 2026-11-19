"""PDF text extraction using PyMuPDF."""

from pathlib import Path
import warnings

import pymupdf as fitz
from langchain_core.documents import Document

from .text_cleaner import clean_text


class PDFLoader:
    """Load each PDF page into a LangChain document."""

    def load(self, file_path: str | Path) -> list[Document]:
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"PDF file does not exist: {path}")
        if path.suffix.lower() != ".pdf":
            raise ValueError(f"Expected a PDF file, received: {path.name}")

        pages: list[Document] = []
        with fitz.open(path) as pdf:
            for page_number, page in enumerate(pdf, start=1):
                text = clean_text(page.get_text("text"))
                pages.append(
                    Document(
                        page_content=text,
                        metadata={
                            "source_filename": path.name,
                            "source_path": str(path.resolve()),
                            "page_number": page_number,
                        },
                    )
                )

        if not any(document.page_content for document in pages):
            warnings.warn(
                f"No extractable text was found in PDF '{path.name}'. "
                "It may contain scanned images and require OCR.",
                UserWarning,
                stacklevel=2,
            )
        return pages
