import json

from langchain_core.messages import HumanMessage

from edumind.graph.tutor_graph import TutorGraph
from edumind.retrieval.models import RetrievalResult


class FakeRetriever:
    def __init__(self):
        self.questions = []

    def retrieve(self, question, course_id, top_k):
        self.questions.append((question, course_id, top_k))
        return [
            RetrievalResult(
                "Gradient descent updates parameters using the learning rate.",
                {"source_filename": "ml.pdf", "page_number": 8},
                1.0,
            )
        ]


class FakeLLM:
    def generate(self, prompt):
        if "Classify the latest" in prompt:
            return '{"intent":"QUESTION"}'
        if "Rewrite the latest" in prompt:
            return '{"standalone_question":"Explain gradient descent"}'
        if "Return only JSON with this shape" in prompt:
            return json.dumps(
                {"answer": "It updates parameters using a learning rate.", "insufficient_context": False}
            )
        return "Hello! How can I help?"


def test_graph_reuses_thread_history_and_retrieves_standalone_question(tmp_path):
    retriever = FakeRetriever()
    graph = TutorGraph(retriever, FakeLLM(), tmp_path / "conversation.sqlite")

    first = graph.invoke("Explain gradient descent", "ml", "thread-a")
    second = graph.invoke("Give me an example", "ml", "thread-a")
    isolated = graph.invoke("Explain gradient descent", "ml", "thread-b")

    assert first["answer"]
    assert second["answer"]
    assert len(graph.history("thread-a")) == 4
    assert len(graph.history("thread-b")) == 2
    assert retriever.questions[-1][0] == "Explain gradient descent"
    graph.close()


def test_graph_falls_back_for_invalid_intent(tmp_path):
    class InvalidLLM(FakeLLM):
        def generate(self, prompt):
            if "Classify the latest" in prompt:
                return '{"intent":"INVALID"}'
            return super().generate(prompt)

    graph = TutorGraph(FakeRetriever(), InvalidLLM(), tmp_path / "conversation.sqlite")
    state = graph.invoke("What is calculus?", "math", "thread")

    assert state["intent"] == "QUESTION"
    graph.close()
