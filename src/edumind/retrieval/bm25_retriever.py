"""BM25 sparse retrieval rebuilt from the course chunks in ChromaDB."""

import re
from collections.abc import Callable

from rank_bm25 import BM25Okapi

from edumind.ingestion.vector_store import ChromaKnowledgeBase

from .models import RetrievalResult


def tokenize(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower(), flags=re.UNICODE)


class BM25Retriever:
    def __init__(
        self,
        knowledge_base: ChromaKnowledgeBase,
        tokenizer: Callable[[str], list[str]] = tokenize,
    ) -> None:
        self.knowledge_base = knowledge_base
        self.tokenizer = tokenizer

    def retrieve(self, question: str, course_id: str, top_k: int = 5) -> list[RetrievalResult]:
        if not question.strip():
            raise ValueError("question must not be empty")
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        documents = self.knowledge_base.get_documents(course_id)
        if not documents:
            return []
        corpus = [self.tokenizer(document.page_content) for document in documents]
        scores = BM25Okapi(corpus).get_scores(self.tokenizer(question))
        ranked = sorted(enumerate(scores), key=lambda item: item[1], reverse=True)[:top_k]
        return [
            RetrievalResult(
                text=documents[index].page_content,
                metadata=documents[index].metadata,
                score=float(score),
                rank=rank,
                sparse_score=float(score),
            )
            for rank, (index, score) in enumerate(ranked, start=1)
        ]
