"""Mistake notebook: listing wrong answers and trying them again without changing mastery."""

import json

import pytest
from fastapi.testclient import TestClient

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.tutor_graph import TutorGraph
from tests.e2e_stub_backend import MCQ_OPTIONS, ScriptedLLM, StubRetriever


@pytest.fixture
def http(tmp_path):
    tutor = TutorGraph(StubRetriever(), ScriptedLLM(), tmp_path / "c.sqlite")
    return TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor))


def take_quiz(http, student="s1", course="math", answers=(MCQ_OPTIONS[1], "Aucune idée", "true")):
    quiz = http.post("/quizzes/generate", json={"student_id": student, "course_id": course, "question_count": 3,
                                                "question_types": ["mcq", "short_answer", "true_false"]}).json()
    ids = [q["id"] for q in quiz["questions"]]
    assert http.post(f"/quizzes/{quiz['id']}/submit",
                     json={"student_id": student, "answers": dict(zip(ids, answers))}).status_code == 200
    return quiz, ids


def notebook(http, student="s1", **params):
    return http.get(f"/students/{student}/mistakes", params=params).json()


def test_lists_only_wrong_answers_with_what_is_needed_to_review(http):
    _, ids = take_quiz(http)
    body = notebook(http)
    assert (body["to_review"], body["fixed"]) == (2, 0)
    assert [m["question_id"] for m in body["mistakes"]] == ids[:2]  # in the order of the quiz
    mcq = next(m for m in body["mistakes"] if m["question_type"] == "mcq")
    assert mcq["your_answer"] == MCQ_OPTIONS[1] and mcq["correct_answer"] == MCQ_OPTIONS[0]
    assert mcq["options"] == MCQ_OPTIONS and mcq["source_page"] == 44 and mcq["explanation"]


def test_an_unsubmitted_quiz_never_exposes_answers(http):
    http.post("/quizzes/generate", json={"student_id": "s1", "course_id": "math", "question_count": 1})
    assert notebook(http)["mistakes"] == []


def test_retry_fixes_a_mistake_without_touching_mastery_or_quiz_results(http):
    quiz, ids = take_quiz(http)
    before = [http.get(f"/students/s1/{p}").json() for p in ("profile", "progress")]
    results = http.get(f"/quizzes/{quiz['id']}/results", params={"student_id": "s1"}).json()
    url = f"/students/s1/mistakes/{ids[0]}/retry"
    wrong = http.post(url, json={"answer": MCQ_OPTIONS[2]}).json()
    assert wrong["fixed"] is False and MCQ_OPTIONS[0] not in json.dumps(wrong)  # the answer is not revealed
    assert http.post(url, json={"answer": MCQ_OPTIONS[0]}).json()["fixed"] is True
    body = notebook(http)
    assert (body["to_review"], body["fixed"]) == (1, 1)
    assert body["mistakes"][-1]["question_id"] == ids[0] and body["mistakes"][-1]["tries"] == 2  # fixed ones go last
    assert [http.get(f"/students/s1/{p}").json() for p in ("profile", "progress")] == before
    assert http.get(f"/quizzes/{quiz['id']}/results", params={"student_id": "s1"}).json() == results


def test_a_later_wrong_try_reopens_the_mistake(http):
    _, ids = take_quiz(http)
    for option in (MCQ_OPTIONS[0], MCQ_OPTIONS[3]):
        http.post(f"/students/s1/mistakes/{ids[0]}/retry", json={"answer": option})
    assert notebook(http)["fixed"] == 0


def test_short_answers_are_graded_again_with_feedback(http):
    _, ids = take_quiz(http)
    body = http.post(f"/students/s1/mistakes/{ids[1]}/retry", json={"answer": "La courbe traverse sa tangente"}).json()
    assert body["fixed"] is True and "tangente" in body["feedback"]


def test_students_and_courses_are_kept_apart(http):
    _, ids = take_quiz(http)
    assert notebook(http, "other")["mistakes"] == []
    assert http.post(f"/students/other/mistakes/{ids[0]}/retry", json={"answer": "x"}).status_code == 404
    assert http.post(f"/students/s1/mistakes/{ids[2]}/retry", json={"answer": "x"}).status_code == 404  # was correct
    assert notebook(http, course_id="history")["mistakes"] == []


def test_a_model_failure_is_reported_and_not_recorded(http, monkeypatch):
    _, ids = take_quiz(http)

    def down(self, prompt):
        raise RuntimeError("HTTP 429")
    monkeypatch.setattr(ScriptedLLM, "generate", down)
    assert http.post(f"/students/s1/mistakes/{ids[1]}/retry", json={"answer": "autre"}).status_code == 502
    assert all(m["tries"] == 0 for m in notebook(http)["mistakes"])
