"""Study lessons on weak topics, and the quiz history of each student with their answers."""

import json

import pytest
from fastapi.testclient import TestClient

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.tutor_graph import TutorGraph
from tests.e2e_stub_backend import MATH_FILE, MCQ_OPTIONS, ScriptedLLM, StubRetriever


class LLM(ScriptedLLM):
    def __init__(self):
        self.prompts, self.replies = [], []

    def generate(self, prompt):
        if "is weak in this topic" not in prompt:
            return super().generate(prompt)
        self.prompts.append(prompt)
        reply = self.replies.pop(0) if self.replies else super().generate(prompt)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def app(tmp_path):
    llm = LLM()
    tutor = TutorGraph(StubRetriever(), llm, tmp_path / "c.sqlite")
    return TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor)), llm


def take(http, answer, student="s1", submit=True):
    quiz = http.post("/quizzes/generate", json={"student_id": student, "course_id": "math", "topic": "Dérivée seconde", "question_count": 1}).json()
    if submit:
        http.post(f"/quizzes/{quiz['id']}/submit", json={"student_id": student, "answers": {quiz["questions"][0]["id"]: answer}})
    return quiz


def study(http, topic="dérivée seconde", student="s1", course="math"):
    return http.post(f"/students/{student}/study", json={"course_id": course, "topic": topic})


# -- study lessons ----------------------------------------------------------------------------------------------
def test_the_lesson_uses_the_students_own_mistakes_and_real_pages(app):
    http, llm = app
    take(http, MCQ_OPTIONS[1])
    lesson = study(http).json()
    assert f"Student answered: {MCQ_OPTIONS[1]}" in llm.prompts[0] and "page 44" in llm.prompts[0]
    assert [(i["page"], i["filename"]) for i in lesson["key_ideas"]] == [(44, MATH_FILE), (None, None)]  # 999 was never read
    assert len(lesson["example"]["steps"]) == 3 and len(lesson["cards"]) == 3 and lesson["corrections"]


def test_a_lesson_is_reused_until_new_answers_arrive(app):
    http, llm = app
    take(http, MCQ_OPTIONS[1])
    assert study(http).json() == study(http, "  DÉRIVÉE seconde ").json() and len(llm.prompts) == 1
    take(http, MCQ_OPTIONS[0])
    study(http)
    assert len(llm.prompts) == 2


def test_another_student_does_not_see_these_mistakes(app):
    http, llm = app
    take(http, MCQ_OPTIONS[1])
    study(http, student="new")
    assert "(none recorded)" in llm.prompts[0] and "Student answered" not in llm.prompts[0]


def test_an_unusable_lesson_is_rewritten_once_then_reported(app):
    http, llm = app
    llm.replies = ['{"goal": "x"}']
    assert study(http).status_code == 200 and "key_ideas" in llm.prompts[1].rsplit("unusable", 1)[1]
    llm.replies = ["not json", "still not"]
    failed = study(http, "autre sujet")
    assert failed.status_code == 422 and "try again" in failed.json()["detail"]
    llm.replies = [RuntimeError("HTTP 429")]
    assert study(http, "autre sujet").status_code == 502


def test_no_lesson_without_course_material(app):
    http, llm = app
    assert study(http, course="empty").status_code == 422 and llm.prompts == []


# -- quiz history -----------------------------------------------------------------------------------------------
def test_each_student_has_their_own_history_with_scores(app):
    http, _ = app
    take(http, MCQ_OPTIONS[0], "amine")
    take(http, MCQ_OPTIONS[1], "sara")
    take(http, None, "sara", submit=False)
    students = http.get("/students").json()
    assert [(s["student_id"], s["name"], s["quizzes"], s["completed"]) for s in students] == [("amine", "amine", 1, 1), ("sara", "sara", 2, 1)]
    listed = http.get("/quizzes", params={"student_id": "sara"}).json()
    assert [(q["status"], q["percentage"], q["correct"], q["questions"]) for q in listed] == [("pending", None, None, 1), ("completed", 0.0, 0, 1)]
    assert listed[1]["completed_at"].endswith("Z") and listed[0]["completed_at"] is None


def test_the_results_show_what_the_student_answered(app):
    http, _ = app
    quiz = take(http, MCQ_OPTIONS[1])
    [answer] = http.get(f"/quizzes/{quiz['id']}/results", params={"student_id": "s1"}).json()["evaluations"]
    assert answer["submitted_answer"] == MCQ_OPTIONS[1] and answer["correct_answer"] == MCQ_OPTIONS[0] and answer["explanation"]


def test_an_open_quiz_never_gives_its_answers(app):
    http, _ = app
    quiz = take(http, None, submit=False)
    assert http.get(f"/quizzes/{quiz['id']}/results", params={"student_id": "s1"}).status_code == 409
    text = json.dumps(http.get(f"/quizzes/{quiz['id']}", params={"student_id": "s1"}).json())
    assert "correct_answer" not in text and "expected_answer" not in text and "explanation" not in text


def test_no_students_yet(app):
    assert app[0].get("/students").json() == []


# -- students ---------------------------------------------------------------------------------------------------
def add(http, name):
    return http.post("/students", json={"name": name})


def test_a_student_is_added_by_name_and_found_again(app):
    http, _ = app
    created = add(http, "  Amine   Ben Salah ")
    assert created.status_code == 201 and created.json()["student_id"] == "amine-ben-salah"
    take(http, MCQ_OPTIONS[0], "amine-ben-salah")
    [student] = http.get("/students").json()
    assert (student["name"], student["completed"]) == ("Amine Ben Salah", 1)


def test_the_same_name_twice_is_refused_but_close_names_get_their_own_id(app):
    http, _ = app
    add(http, "Élève Un")
    assert add(http, "élève  un").status_code == 409
    assert add(http, "Eleve-Un").json()["student_id"] == "eleve-un-2"
    take(http, None, "smoke", submit=False)  # created before names existed
    assert add(http, "Smoke").status_code == 409


def test_names_in_arabic_work_and_empty_ones_do_not(app):
    http, _ = app
    created = add(http, "سليمان").json()
    assert created["name"] == "سليمان" and created["student_id"].startswith("student-")
    assert add(http, "   ").status_code == 422 and add(http, "x" * 81).status_code == 422
    assert len(http.get("/students").json()) == 1
