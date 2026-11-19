"""Hybrid dense plus BM25 retrieval."""

from .bm25_retriever import BM25Retriever
from .dense_retriever import DenseRetriever
from .models import RetrievalResult
from .rrf import reciprocal_rank_fusion


class HybridRetriever:
    def __init__(
        self,
        dense: DenseRetriever,
        sparse: BM25Retriever,
        rrf_constant: int = 60,
    ) -> None:
        self.dense = dense
        self.sparse = sparse
        self.rrf_constant = rrf_constant

    def retrieve(
        self, question: str, course_id: str, top_k: int = 5, candidate_k: int | None = None
    ) -> list[RetrievalResult]:
        candidates = candidate_k or top_k
        return reciprocal_rank_fusion(
            [
                self.dense.retrieve(question, course_id, candidates),
                self.sparse.retrieve(question, course_id, candidates),
            ],
            constant=self.rrf_constant,
            top_k=top_k,
        )
