"""Configurable, token-aware document chunking."""

import re
from collections.abc import Callable

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter


def approximate_token_count(text: str) -> int:
    """Count words and punctuation as a dependency-free token approximation."""
    return len(re.findall(r"\w+|[^\w\s]", text, flags=re.UNICODE))


class DocumentChunker:
    def __init__(
        self,
        chunk_size: int = 700,
        chunk_overlap: int = 100,
        length_function: Callable[[str], int] = approximate_token_count,
    ) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        if chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be non-negative and smaller than chunk_size")
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            length_function=length_function,
            separators=["\n\n", "\n", ". ", " ", ""],
            add_start_index=True,
        )

    def split_documents(self, documents: list[Document], course_id: str) -> list[Document]:
        if not course_id.strip():
            raise ValueError("course_id must not be empty")
        chunks = self._splitter.split_documents(documents)
        per_page_indices: dict[tuple[str, int], int] = {}
        for chunk in chunks:
            source = str(chunk.metadata.get("source_filename", ""))
            page_number = int(chunk.metadata.get("page_number", 0))
            key = (source, page_number)
            chunk_index = per_page_indices.get(key, 0)
            per_page_indices[key] = chunk_index + 1
            chunk.metadata.update(
                {
                    "course_id": course_id,
                    "source_filename": source,
                    "page_number": page_number,
                    "chunk_index": chunk_index,
                }
            )
        return chunks
