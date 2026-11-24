"""Phase 5 through the HTTP API: math answer notes, quiz validation errors, equivalent answers."""

import json

from fastapi.testclient import TestClient

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.tutor_graph import TutorGraph
from tests.test_grading import question
from tests.test_math_quiz import GOOD, MathLLM, MathRetriever, sa
from tests.test_math_tutoring import result


class ApiLLM(MathLLM):
    def generate(self, prompt):
        if "Classify the latest" in prompt:
            return json.dumps({"intent": "QUESTION"})
        if "Rewrite the latest" in prompt:
            return json.dumps({"standalone_question": "Dérivée de (u^n) ?"})
        if "Return only JSON with this shape" in prompt:
            return json.dumps({"answer": "Voir p. 140 et page 9: $(u^n)'=nu'u^{n-1}$.",
                               "insufficient_context": False, "cited_pages": [140]})
        return super().generate(prompt)


def client(tmp_path, llm):
    tutor = TutorGraph(MathRetriever(), llm, tmp_path / "c.sqlite")
    settings = Settings(quiz_database_path=tmp_path / "l.sqlite")
    return TestClient(create_app(settings=settings, tutor=tutor)), tutor


def test_message_endpoint_returns_math_answer_with_honest_notes(tmp_path):
    http, tutor = client(tmp_path, ApiLLM([]))
    try:
        body = http.post("/conversations/c1/messages",
                         json={"course_id": "math", "message": "dérivée de (2x+1)^3 ?"}).json()
    finally:
        tutor.close()
    assert "page(s) 9" in body["answer"]
    assert body["sources"][0]["page_number"] == 140
    assert body["insufficient_context"] is False


def test_quiz_endpoint_validation_failure_is_a_422_with_the_reason(tmp_path):
    wrong = sa("Dérivée de $(2x+1)^3$ ?", "3(2x+1)^2")
    llm = ApiLLM([[wrong], [wrong]], solver=[{"index": 1, "answer": "6(2x+1)^2"}])
    http, tutor = client(tmp_path, llm)
    try:
        response = http.post("/quizzes/generate", json={
            "student_id": "s1", "course_id": "math", "topic": "derivatives", "question_count": 1,
            "question_types": ["short_answer"]})
    finally:
        tutor.close()
    assert response.status_code == 422
    assert "failed validation" in response.json()["detail"]


def test_quiz_roundtrip_accepts_equivalent_answer(tmp_path):
    llm = ApiLLM([[GOOD]], solver=[{"index": 1, "answer": "6(2x+1)^2"}])
    http, tutor = client(tmp_path, llm)
    try:
        quiz = http.post("/quizzes/generate", json={
            "student_id": "s1", "course_id": "math", "topic": "derivatives", "question_count": 1,
            "question_types": ["short_answer"]}).json()
        assert quiz["math_validation"]["verified_questions"] == 1
        qid = quiz["questions"][0]["id"]
        graded = http.post(f"/quizzes/{quiz['id']}/submit",
                           json={"student_id": "s1", "answers": {qid: "6(1+2x)^2"}}).json()
    finally:
        tutor.close()
    assert graded["correct_answers"] == 1 and graded["percentage"] == 100
