import json

from edumind.rag.rag_chain import RAGService
from edumind.retrieval.models import RetrievalResult


class FakeRetriever:
    def retrieve(self, question, course_id, top_k):
        return [
            RetrievalResult(
                "A derivative measures rate of change.",
                {"source_filename": "math.pdf", "page_number": 4},
                1.0,
            )
        ]


class FakeLLM:
    def generate(self, prompt):
        assert "rate of change" in prompt
        return json.dumps({"answer": "A derivative measures rate of change.", "insufficient_context": False})


def test_rag_response_uses_retrieved_citations():
    response = RAGService(FakeRetriever(), FakeLLM()).ask("What is a derivative?", "math")

    assert response.insufficient_context is False
    assert response.sources[0].filename == "math.pdf"
    assert response.sources[0].page_number == 4


class EmptyRetriever:
    def retrieve(self, question, course_id, top_k):
        return []


class InsufficientLLM:
    def generate(self, prompt):
        return json.dumps({"answer": "The course context is insufficient.", "insufficient_context": True})


def test_rag_marks_empty_retrieval_as_insufficient():
    response = RAGService(EmptyRetriever(), InsufficientLLM()).ask("Unknown?", "math")

    assert response.insufficient_context is True
    assert response.sources == []
