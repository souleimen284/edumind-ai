"""Regression: non-ASCII French text survives the whole API round trip as valid UTF-8.

Background: Windows PowerShell 5.1's Invoke-RestMethod decodes a response that has no charset in
its Content-Type as ISO-8859-1, which shows 'dérive' as 'dÃ©rive'. The server's bytes are correct;
these tests pin that, so a future change that breaks the encoding on our side is caught, and a
client-side garbling is not mistaken for a server bug.
"""

import json

from fastapi.testclient import TestClient

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.tutor_graph import TutorGraph
from tests.test_math_api import ApiLLM
from tests.test_math_quiz import GOOD
from tests.test_math_tutoring import result

FRENCH = "Règle du produit : (u·v)' = u'v + uv' — conçu pour répondre à vos études, où l'on dérive."


class RecordingRetriever:
    def __init__(self):
        self.questions = []

    def retrieve(self, question, course_id, top_k):
        self.questions.append(question)
        return [result(FRENCH, 43, kind="property")]


class FrenchLLM(ApiLLM):
    def generate(self, prompt):
        if "Return only JSON with this shape" in prompt:
            return json.dumps({"answer": FRENCH, "insufficient_context": False, "cited_pages": [43]},
                              ensure_ascii=False)
        return super().generate(prompt)


def make_client(tmp_path, llm=None):
    retriever = RecordingRetriever()
    tutor = TutorGraph(retriever, llm or FrenchLLM([]), tmp_path / "c.sqlite")
    client = TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor))
    return client, tutor, retriever


def test_answer_and_sources_are_valid_utf8_on_the_wire(tmp_path):
    client, tutor, _ = make_client(tmp_path)
    try:
        response = client.post("/conversations/u1/messages",
                               json={"course_id": "math", "message": "dérivée d'un produit ?"})
    finally:
        tutor.close()
    raw = response.content
    decoded = raw.decode("utf-8")  # must not raise
    assert "ç".encode("utf-8") in raw and "é".encode("utf-8") in raw  # literal UTF-8 bytes, not mojibake
    assert "Ã" not in decoded
    body = json.loads(decoded)
    assert FRENCH in body["answer"]
    assert body["sources"][0]["relevant_excerpt"] == FRENCH


def test_utf8_request_reaches_the_retriever_unchanged(tmp_path):
    client, tutor, retriever = make_client(tmp_path)
    message = "Comment calcule-t-on la dérivée d'un produit de deux fonctions ?"
    try:
        client.post("/conversations/u2/messages", content=json.dumps({"course_id": "math", "message": message},
                    ensure_ascii=False).encode("utf-8"), headers={"Content-Type": "application/json; charset=utf-8"})
    finally:
        tutor.close()
    assert retriever.questions == [message]


def test_history_endpoint_keeps_accents(tmp_path):
    client, tutor, _ = make_client(tmp_path)
    try:
        client.post("/conversations/u3/messages", json={"course_id": "math", "message": "dérivée d'un produit ?"})
        history = client.get("/conversations/u3/history")
    finally:
        tutor.close()
    texts = [m["content"] for m in history.json()["messages"]]
    assert "dérivée d'un produit ?" in texts and any("conçu" in t for t in texts)
    assert "Ã" not in history.content.decode("utf-8")


def test_quiz_text_keeps_accents(tmp_path):
    from tests.test_math_quiz import MathLLM
    llm = MathLLM([[GOOD]], solver=[{"index": 1, "answer": "6(2x+1)^2"}])
    # the quiz service uses the tutor's retriever/llm: give it a math retriever with accents
    from tests.test_math_quiz import MathRetriever
    tutor = TutorGraph(MathRetriever(), llm, tmp_path / "c.sqlite")
    client = TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor))
    try:
        response = client.post("/quizzes/generate", json={
            "student_id": "s1", "course_id": "math", "topic": "dérivées", "question_count": 1,
            "question_types": ["short_answer"]})
    finally:
        tutor.close()
    assert response.status_code == 200
    assert "Dérivée" in response.content.decode("utf-8") and "Ã" not in response.content.decode("utf-8")
