"""Dense retrieval adapter around the Milestone 1 Chroma store."""

from edumind.ingestion.vector_store import ChromaKnowledgeBase

from .models import RetrievalResult


class DenseRetriever:
    def __init__(self, knowledge_base: ChromaKnowledgeBase) -> None:
        self.knowledge_base = knowledge_base

    def retrieve(self, question: str, course_id: str, top_k: int = 5) -> list[RetrievalResult]:
        return [
            RetrievalResult(
                text=result.text,
                metadata=result.metadata,
                score=result.relevance_score,
                rank=index,
                dense_score=result.relevance_score,
            )
            for index, result in enumerate(
                self.knowledge_base.search(question, course_id, top_k), start=1
            )
        ]
