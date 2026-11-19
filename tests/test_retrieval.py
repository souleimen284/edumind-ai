from pathlib import Path

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from edumind.ingestion.vector_store import ChromaKnowledgeBase
from edumind.retrieval.bm25_retriever import BM25Retriever
from edumind.retrieval.dense_retriever import DenseRetriever
from edumind.retrieval.hybrid_retriever import HybridRetriever
from edumind.retrieval.models import RetrievalResult
from edumind.retrieval.rrf import reciprocal_rank_fusion


class FakeEmbeddings(Embeddings):
    def embed_documents(self, texts):
        return [[float(index), 1.0] for index, _ in enumerate(texts)]

    def embed_query(self, text):
        return [0.0, 1.0]


def make_store(path: Path) -> ChromaKnowledgeBase:
    store = ChromaKnowledgeBase(path, FakeEmbeddings())
    store.add_documents(
        [
            Document(
                page_content="derivative calculus rate of change",
                metadata={"source_filename": "math.pdf", "page_number": 1, "chunk_index": 0},
            ),
            Document(
                page_content="matrix algebra rows and columns",
                metadata={"source_filename": "math.pdf", "page_number": 2, "chunk_index": 0},
            ),
        ],
        "math",
    )
    return store


def test_bm25_keyword_retrieval_and_course_filtering(tmp_path):
    store = make_store(tmp_path / "db")
    results = BM25Retriever(store).retrieve("derivative", "math")

    assert results[0].page_number == 1
    assert BM25Retriever(store).retrieve("derivative", "physics") == []


def test_rrf_deduplicates_and_combines_ranks():
    first = RetrievalResult("same", {"page_number": 1}, 0.9)
    second = RetrievalResult("same", {"page_number": 1}, 0.2)
    other = RetrievalResult("other", {"page_number": 2}, 0.8)

    results = reciprocal_rank_fusion([[first, other], [second]], constant=60)

    assert len(results) == 2
    assert results[0].text == "same"
    assert results[0].rrf_score == 2 / 61


def test_hybrid_retrieval_returns_course_chunks(tmp_path):
    store = make_store(tmp_path / "db")
    retriever = HybridRetriever(DenseRetriever(store), BM25Retriever(store))

    results = retriever.retrieve("derivative", "math", top_k=2)

    assert len(results) == 2
    assert all(result.metadata["course_id"] == "math" for result in results)
