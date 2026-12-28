"""Progress report: dated results and chapters of the book, from stored answers only."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from langchain_core.documents import Document
from sqlalchemy import update

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.tutor_graph import TutorGraph
from edumind.learning.db import create_session_factory
from edumind.learning.models import Quiz
from edumind.learning.report import book_chapters, next_chapters
from tests.e2e_stub_backend import MATH_FILE, MCQ_OPTIONS, ScriptedLLM, StubRetriever


def pages(title, numbers, filename=MATH_FILE):
    return [Document(page_content="x", metadata={"chapter_title": title, "page_number": n, "source_filename": filename}) for n in numbers]


BOOK = [*pages("Limites", range(7, 35)), *pages("Dérivabilité", range(35, 59)), *pages("Primitives", range(99, 117)), *pages("", [1, 2, 3])]


class Store:
    def has_course(self, course_id):
        return course_id == "math"

    def get_documents(self, course_id):
        return BOOK

    def list_courses(self):
        return []


@pytest.fixture
def http(tmp_path):
    tutor = TutorGraph(StubRetriever(), ScriptedLLM(), tmp_path / "c.sqlite")
    client = TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor, knowledge_base=Store()))
    client.db = tmp_path / "l.sqlite"
    return client


def take(http, answer, when, student="s1", course="math"):
    quiz = http.post("/quizzes/generate", json={"student_id": student, "course_id": course, "question_count": 1}).json()
    http.post(f"/quizzes/{quiz['id']}/submit", json={"student_id": student, "answers": {quiz["questions"][0]["id"]: answer}})
    with create_session_factory(http.db).begin() as session:
        session.execute(update(Quiz).where(Quiz.id == quiz["id"]).values(completed_at=when))
    return quiz


def report(http, student="s1", course="math"):
    return http.get(f"/students/{student}/report", params={"course_id": course} if course else {}).json()


def test_quizzes_are_dated_in_utc_oldest_first(http):
    take(http, MCQ_OPTIONS[0], datetime(2026, 12, 22, 23, 30))
    take(http, MCQ_OPTIONS[1], datetime(2026, 12, 21, 9, 0))
    quizzes = report(http)["quizzes"]
    assert [(q["completed_at"], q["percentage"], q["correct"], q["questions"]) for q in quizzes] == [
        ("2026-12-21T09:00:00Z", 0.0, 0, 1), ("2026-12-22T23:30:00Z", 100.0, 1, 1)]


def test_answers_are_counted_in_the_chapter_of_their_page(http):
    take(http, MCQ_OPTIONS[0], datetime(2026, 12, 21))  # the stub question comes from page 44
    body = report(http)
    assert [(c["title"], c["first_page"], c["questions"], c["correct"]) for c in body["chapters"]] == [
        ("Limites", 7, 0, 0), ("Dérivabilité", 35, 1, 1), ("Primitives", 99, 0, 0)]
    assert body["next_chapters"] == ["Primitives", "Limites"]  # what follows first, then what was skipped


def test_a_new_student_gets_the_chapters_and_a_place_to_start(http):
    body = report(http, "new")
    assert body["quizzes"] == [] and body["next_chapters"] == ["Limites", "Dérivabilité"]


def test_students_and_courses_are_separate_and_a_course_without_chapters_works(http):
    take(http, MCQ_OPTIONS[0], datetime(2026, 12, 21))
    assert report(http, "other")["quizzes"] == []
    history = report(http, course="history")
    assert history["quizzes"] == [] and history["chapters"] == [] and history["next_chapters"] == []


def test_all_courses_together_have_quizzes_but_no_chapters(http):
    take(http, MCQ_OPTIONS[0], datetime(2026, 12, 21))
    take(http, "x", datetime(2026, 12, 22), course="history")
    body = report(http, course=None)
    assert len(body["quizzes"]) == 2 and body["chapters"] == []


def test_retried_mistakes_are_listed_apart(http):
    quiz = take(http, MCQ_OPTIONS[1], datetime(2026, 12, 21))
    http.post(f"/students/s1/mistakes/{quiz['questions'][0]['id']}/retry", json={"answer": MCQ_OPTIONS[0]})
    body = report(http)
    assert [r["fixed"] for r in body["reviews"]] == [True] and body["quizzes"][0]["percentage"] == 0


def test_chapter_names_are_cleaned_as_in_the_physics_book():
    documents = [*pages("Evolution de systèmes \x04 La bobine ; le dipôle RL", [44, 45, 46]),
                 *pages("Evolution de systèmes électriques \x04 La bobine ; le dipôle RL", [56]),
                 *pages("Physique atomique et nucléaire \x04 Le noyau atomique", [272, 273, 274]),
                 *pages("Physique atomique et nucléaire Spectre atomique", [248, 249, 250]),
                 *pages("Ondes Ondes mécaniques progressives", [192, 193, 194]), *pages("Bruit", [300])]
    chapters = book_chapters(documents)
    assert [c["title"] for c in chapters] == ["La bobine ; le dipôle RL", "Ondes mécaniques progressives", "Spectre atomique", "Le noyau atomique"]
    assert chapters[0]["pages"] == {44, 45, 46, 56}


def test_no_next_chapter_when_all_are_practised():
    assert next_chapters([{"title": "A", "questions": 1}]) == [] and next_chapters([]) == []
