"""Phase 1 tests: student profile built from stored quiz history, and its API."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from edumind.api.quizzes import create_quiz_router
from edumind.learning.db import create_session_factory
from edumind.learning.schemas import QuizGenerateRequest
from edumind.learning.services import QuizService
from tests.test_grading import FakeRetriever, ScriptedLLM, question


def make_service(path):
    llm = ScriptedLLM([])
    return QuizService(create_session_factory(path), FakeRetriever(), llm), llm


def run_quiz(service, llm, results, topic="derivatives", course="math", student="student-1"):
    """Generate and submit a quiz where results[i] says whether answer i is correct."""
    llm.questions = [question(f"{topic} question {index} of {len(results)} "
                              f"#{len(service.list_quizzes(student))}") for index in range(len(results))]
    quiz = service.generate(QuizGenerateRequest(
        student_id=student, course_id=course, topic=topic, question_count=len(results),
    ))
    answers = {
        item["id"]: "Tangent slope" if is_correct else "Area"
        for item, is_correct in zip(quiz["questions"], results)
    }
    return service.submit(quiz["id"], student, answers)


def topic(profile, name, course="math"):
    return next(item for item in profile["topics"] if item["topic"] == name and item["course_id"] == course)


def test_profile_persists_across_service_restarts(tmp_path):
    path = tmp_path / "learning.sqlite"
    service, llm = make_service(path)
    run_quiz(service, llm, [True, False, True, True, False])
    before = service.profile("student-1")

    restarted, _ = make_service(path)  # new engine and session factory, same database file
    after = restarted.profile("student-1")

    assert after == before
    assert after["totals"] == {
        "quizzes_completed": 1, "questions_answered": 5, "correct_answers": 3,
        "overall_percentage": 60.0,
    }


def test_unknown_student_gets_an_empty_profile(tmp_path):
    service, _ = make_service(tmp_path / "learning.sqlite")

    profile = service.profile("nobody")

    assert profile["topics"] == []
    assert profile["quiz_history"] == []
    assert profile["totals"]["quizzes_completed"] == 0


def test_history_is_ordered_oldest_to_newest_and_shows_improvement(tmp_path):
    service, llm = make_service(tmp_path / "learning.sqlite")
    run_quiz(service, llm, [True, False, False, False, False])  # 20%
    run_quiz(service, llm, [True, True, True, True, False])     # 80%

    profile = service.profile("student-1")
    summary = topic(profile, "derivatives")

    assert [entry["percentage"] for entry in summary["history"]] == [20.0, 80.0]
    assert [entry["percentage"] for entry in profile["quiz_history"]] == [20.0, 80.0]
    assert summary["status"] == "improving"
    assert summary["questions_answered"] == 10
    assert summary["quizzes_taken"] == 2


def test_two_wrong_answers_do_not_make_a_student_consistently_weak(tmp_path):
    service, llm = make_service(tmp_path / "learning.sqlite")
    run_quiz(service, llm, [False])
    run_quiz(service, llm, [False])

    summary = topic(service.profile("student-1"), "derivatives")

    assert "consistently_low" not in summary["flags"]
    assert summary["mastery_level"] == "insufficient_data"
    assert summary["status"] == "insufficient_data"
    assert summary["confidence"] == "low"


def test_consistently_low_student_is_listed_for_attention(tmp_path):
    service, llm = make_service(tmp_path / "learning.sqlite")
    for _ in range(3):
        run_quiz(service, llm, [False, False])

    profile = service.profile("student-1")
    summary = topic(profile, "derivatives")

    assert summary["status"] == "consistently_low"
    assert summary["mastery_level"] == "weak"
    assert summary["needs_attention"] is True
    assert profile["attention_topics"] == [{"course_id": "math", "topic": "derivatives"}]


def test_strong_topic_is_not_flagged(tmp_path):
    service, llm = make_service(tmp_path / "learning.sqlite")
    run_quiz(service, llm, [True] * 5)
    run_quiz(service, llm, [True] * 5)

    profile = service.profile("student-1")

    assert topic(profile, "derivatives")["status"] == "on_track"
    assert topic(profile, "derivatives")["mastery_level"] == "strong"
    assert profile["attention_topics"] == []


def test_topics_are_grouped_by_normalized_name_and_sorted_by_urgency(tmp_path):
    service, llm = make_service(tmp_path / "learning.sqlite")
    run_quiz(service, llm, [True] * 5, topic="Derivatives ")
    run_quiz(service, llm, [True] * 5, topic="derivatives")
    run_quiz(service, llm, [False] * 3, topic="limits")
    run_quiz(service, llm, [False] * 3, topic="limits")

    profile = service.profile("student-1")

    assert [item["topic"] for item in profile["topics"]] == ["limits", "derivatives"]
    assert topic(profile, "derivatives")["quizzes_taken"] == 2


def test_profile_is_isolated_per_student_and_filterable_by_course(tmp_path):
    service, llm = make_service(tmp_path / "learning.sqlite")
    run_quiz(service, llm, [True] * 4, course="math", student="alice")
    run_quiz(service, llm, [False] * 4, course="physics", student="alice")
    run_quiz(service, llm, [False] * 4, course="math", student="bob")

    alice = service.profile("alice")
    alice_math = service.profile("alice", "math")

    assert {(item["course_id"], item["topic"]) for item in alice["topics"]} == {
        ("math", "derivatives"), ("physics", "derivatives")}
    assert [item["course_id"] for item in alice_math["topics"]] == ["math"]
    assert topic(alice_math, "derivatives")["mastery_level"] in {"strong", "developing"}
    assert service.profile("bob")["totals"]["quizzes_completed"] == 1


def test_unsubmitted_quizzes_do_not_count(tmp_path):
    service, llm = make_service(tmp_path / "learning.sqlite")
    llm.questions = [question("pending question")]
    service.generate(QuizGenerateRequest(student_id="student-1", course_id="math", question_count=1))

    assert service.profile("student-1")["topics"] == []


def test_progress_keeps_its_fields_and_adds_mastery_details(tmp_path):
    service, llm = make_service(tmp_path / "learning.sqlite")
    run_quiz(service, llm, [True, True, True, False, False])

    progress = service.progress("student-1", "math")[0]

    assert progress["topic"] == "derivatives"
    assert progress["attempts"] == 5
    assert progress["average_score"] == 60.0  # plain cumulative percentage, unchanged meaning
    assert progress["mastery_level"] == "needs_practice"  # (30 + 10) / (50 + 20) = 57.1
    assert progress["mastery_score"] == pytest.approx(57.1, abs=0.1)
    assert progress["status"] == "isolated_mistakes"


def test_stored_mastery_level_cache_is_updated_on_submit(tmp_path):
    from sqlalchemy import select
    from edumind.learning.models import TopicProgress

    path = tmp_path / "learning.sqlite"
    service, llm = make_service(path)
    run_quiz(service, llm, [True, True, True, True, True])

    with service.session_factory() as session:
        stored = session.scalar(select(TopicProgress))
    assert stored.mastery_level == "strong"


def test_profile_endpoint(tmp_path):
    service, llm = make_service(tmp_path / "learning.sqlite")
    run_quiz(service, llm, [True, True, False, True, True])
    app = FastAPI()
    app.include_router(create_quiz_router(service))
    client = TestClient(app)

    response = client.get("/students/student-1/profile")
    filtered = client.get("/students/student-1/profile", params={"course_id": "physics"})
    unknown = client.get("/students/ghost/profile")

    assert response.status_code == 200
    body = response.json()
    assert body["student_id"] == "student-1"
    assert body["topics"][0]["topic"] == "derivatives"
    assert body["totals"]["questions_answered"] == 5
    assert filtered.json()["topics"] == []
    assert unknown.status_code == 200 and unknown.json()["topics"] == []


def test_recommendations_endpoint_handles_topics_with_too_little_data(tmp_path):
    service, llm = make_service(tmp_path / "learning.sqlite")
    run_quiz(service, llm, [True])
    app = FastAPI()
    app.include_router(create_quiz_router(service))

    recommendation = TestClient(app).get("/students/student-1/recommendations").json()[0]

    assert "strong" not in recommendation["recommendation"].lower()
    assert recommendation["priority"] == "low"
