from pathlib import Path

from langchain_core.embeddings import Embeddings
from langchain_core.documents import Document

from edumind.ingestion.vector_store import ChromaKnowledgeBase


class FakeEmbeddings(Embeddings):
    def embed_documents(self, texts):
        return [[float(len(text)), 1.0] for text in texts]

    def embed_query(self, text):
        return [float(len(text)), 1.0]


def test_add_search_persists_and_filters_by_course(tmp_path: Path):
    database = tmp_path / "chroma"
    store = ChromaKnowledgeBase(database, FakeEmbeddings())
    docs = [
        Document(
            page_content="calculus derivative",
            metadata={"source_filename": "math.pdf", "page_number": 2},
        )
    ]

    assert store.add_documents(docs, "math") == 1
    assert store.search("derivative", "math", top_k=5)[0].page_number == 2
    assert store.search("derivative", "physics") == []

    reopened = ChromaKnowledgeBase(database, FakeEmbeddings())
    assert reopened.search("derivative", "math")[0].source_filename == "math.pdf"


def test_reingesting_same_documents_does_not_duplicate(tmp_path: Path):
    store = ChromaKnowledgeBase(tmp_path / "chroma", FakeEmbeddings())
    docs = [
        Document(
            page_content="same text",
            metadata={"source_filename": "a.pdf", "page_number": 1},
        )
    ]

    assert store.add_documents(docs, "course") == 1
    assert store.add_documents(docs, "course") == 0
    assert store._client.get_collection("course_course").count() == 1
