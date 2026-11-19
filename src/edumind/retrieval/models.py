"""Shared retrieval result types."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RetrievalResult:
    text: str
    metadata: dict[str, Any]
    score: float
    rank: int = 0
    dense_score: float | None = None
    sparse_score: float | None = None
    rrf_score: float | None = None

    @property
    def page_number(self) -> int:
        return int(self.metadata.get("page_number", 0))

    @property
    def source_filename(self) -> str:
        return str(self.metadata.get("source_filename", ""))

    @property
    def key(self) -> str:
        fingerprint = self.metadata.get("document_fingerprint", "")
        chunk_index = self.metadata.get("chunk_index", "")
        return f"{fingerprint}:{self.source_filename}:{self.page_number}:{chunk_index}:{self.text}"
