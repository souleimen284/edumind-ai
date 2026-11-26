"""Phase 3 tests: recommendations are grounded in the student's actual performance."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from edumind.api.quizzes import create_quiz_router
from edumind.learning.db import create_session_factory
from edumind.learning.schemas import QuizGenerateRequest
from edumind.learning.services import QuizService
from edumind.retrieval.models import RetrievalResult
from tests.test_grading import ScriptedLLM, question
from tests.test_profile import run_quiz


class RecordingRetriever:
    def __init__(self, fail=False):
        self.queries = []
        self.fail = fail

    def retrieve(self, query, course_id, top_k):
        self.queries.append((query, course_id, top_k))
        if self.fail:
            raise RuntimeError("index unavailable")
        return [
            RetrievalResult("The chain rule differentiates composite functions. " * 10,
                            {"source_filename": "math.pdf", "page_number": 42}, 1.0),
            # the page the scripted quizzes cite (generated quizzes must cite a retrieved page)
            RetrievalResult("A derivative is the slope of a tangent.",
                            {"source_filename": "math.pdf", "page_number": 10}, 0.9),
        ]


@pytest.fixture
def env(tmp_path):
    llm = ScriptedLLM([])
    retriever = RecordingRetriever()
    service = QuizService(create_session_factory(tmp_path / "learning.sqlite"), retriever, llm)
    return service, llm, retriever


_counter = {"n": 0}


def run_short_answers(service, llm, outcomes, topic="derivatives", student="student-1"):
    """outcomes: list of (score, missing_concepts) for each short-answer question."""
    _counter["n"] += 1
    llm.questions = [question(f"short question {_counter['n']}-{i}", "short_answer")
                     for i in range(len(outcomes))]
    llm.grades = [{"score": score, "feedback": "feedback", "missing_concepts": concepts}
                  for score, concepts in outcomes]
    quiz = service.generate(QuizGenerateRequest(
        student_id=student, course_id="math", topic=topic, question_count=len(outcomes),
        question_types=["short_answer"],
    ))
    return service.submit(quiz["id"], student, {item["id"]: "my answer" for item in quiz["questions"]})


def only(recommendations, topic="derivatives"):
    matches = [item for item in recommendations if item["topic"] == topic]
    assert len(matches) == 1
    return matches[0]


def test_no_history_means_no_recommendations(env):
    service, _, retriever = env

    assert service.recommendations("newcomer") == []
    assert retriever.queries == []


def test_consistently_low_student_gets_a_high_priority_review_with_course_pages(env):
    service, llm, retriever = env
    for _ in range(3):
        run_quiz(service, llm, [False, False])

    item = only(service.recommendations("student-1"))

    assert item["priority"] == "high"
    assert item["type"] == "review_and_practice"
    assert item["evidence"]["status"] == "consistently_low"
    assert item["evidence"]["mastery_level"] == "weak"
    assert "weak" in item["reason"] and "consistently_low" in item["reason"]
    assert item["suggested_difficulty"] == "easy"
    assert item["sources"][0]["filename"] == "math.pdf"
    assert item["sources"][0]["page_number"] == 42
    assert len(item["sources"][0]["relevant_excerpt"]) <= 300
    assert retriever.queries[-1][:2] == ("derivatives", "math")  # the recommendation's own lookup


def test_recommendation_offers_a_targeted_quiz_request_without_fixing_difficulty(env):
    service, llm, _ = env
    for _ in range(3):
        run_quiz(service, llm, [False, False])

    item = only(service.recommendations("student-1"))
    quiz_action = next(action for action in item["actions"] if action["type"] == "generate_quiz")

    assert quiz_action["endpoint"] == "POST /quizzes/generate"
    assert quiz_action["request"]["topic"] == "derivatives"
    assert quiz_action["request"]["student_id"] == "student-1"
    assert quiz_action["request"]["course_id"] == "math"
    assert "difficulty" not in quiz_action["request"]  # the adaptive engine decides
    assert any(action["type"] == "review_topic" for action in item["actions"])


def test_the_targeted_quiz_request_can_be_used_as_is(env):
    service, llm, _ = env
    for _ in range(3):
        run_quiz(service, llm, [False, False])
    action = next(a for a in only(service.recommendations("student-1"))["actions"] if a["type"] == "generate_quiz")
    llm.questions = [question(f"targeted {i}") for i in range(action["request"]["question_count"])]

    quiz = service.generate(QuizGenerateRequest(**action["request"]))

    assert quiz["topic"] == "derivatives"
    assert quiz["difficulty"] == "easy"  # weak topic -> foundational questions


def test_repeated_mistakes_name_the_concepts_the_student_keeps_missing(env):
    service, llm, retriever = env
    run_short_answers(service, llm, [(2, ["Chain Rule"]), (9, []), (3, ["chain rule", "limits"])])
    run_short_answers(service, llm, [(8, []), (2, ["chain rule"]), (7, [])])

    item = only(service.recommendations("student-1"))

    assert item["evidence"]["status"] == "repeated_mistakes"
    assert item["evidence"]["missed_concepts"][0] == {"concept": "chain rule", "count": 3}
    assert "chain rule" in item["recommendation"]
    assert "missed concepts: chain rule" in item["reason"]
    assert retriever.queries[-1][0].startswith("derivatives chain rule")


def test_a_single_mistake_gets_a_light_low_priority_nudge(env):
    service, llm, _ = env
    run_quiz(service, llm, [True, True, True, True, False])

    item = only(service.recommendations("student-1"))

    assert item["evidence"]["status"] == "single_mistake"
    assert item["type"] == "quick_review"
    assert item["priority"] == "low"
    assert item["sources"]


def test_a_bad_first_quiz_is_raised_to_high_priority_by_the_mastery_level(env):
    service, llm, _ = env
    run_quiz(service, llm, [False, False, False, False, True])  # status isolated, level weak

    item = only(service.recommendations("student-1"))

    assert item["evidence"]["status"] == "isolated_mistakes"
    assert item["evidence"]["mastery_level"] == "weak"
    assert item["priority"] == "high"


def test_an_improving_student_is_encouraged_not_alarmed(env):
    service, llm, _ = env
    run_quiz(service, llm, [True, False, False, False, False])
    run_quiz(service, llm, [True, True, True, True, False])

    item = only(service.recommendations("student-1"))

    assert item["type"] == "keep_practising"
    assert "improving" in item["recommendation"]
    assert "latest 80% vs 20% earlier" in item["recommendation"]
    assert item["priority"] == "medium"  # level is still needs_practice
    assert item["sources"] == []


def test_a_regressing_student_gets_a_high_priority_review(env):
    service, llm, _ = env
    run_quiz(service, llm, [True, True, True, True, False])
    run_quiz(service, llm, [True, False, False, False, False])

    item = only(service.recommendations("student-1"))

    assert item["evidence"]["status"] == "regressing"
    assert item["priority"] == "high"
    assert "dropped" in item["recommendation"]


def test_a_strong_student_is_pointed_forward(env):
    service, llm, _ = env
    run_quiz(service, llm, [True] * 5)
    run_quiz(service, llm, [True] * 5)

    item = only(service.recommendations("student-1"))
    quiz_action = next(a for a in item["actions"] if a["type"] == "generate_quiz")

    assert item["type"] == "advance"
    assert item["priority"] == "low"
    assert "short_answer" in quiz_action["request"]["question_types"]
    assert item["sources"] == []


def test_too_little_data_asks_for_more_answers_instead_of_judging(env):
    service, llm, _ = env
    run_quiz(service, llm, [False])

    item = only(service.recommendations("student-1"))

    assert item["type"] == "collect_more_evidence"
    assert item["priority"] == "low"
    assert "1 answered so far" in item["recommendation"]
    assert item["evidence"]["mastery_level"] == "insufficient_data"


def test_most_urgent_topics_come_first_and_limit_applies(env):
    service, llm, _ = env
    run_quiz(service, llm, [True] * 5, topic="limits")
    run_quiz(service, llm, [True] * 5, topic="limits")
    for _ in range(3):
        run_quiz(service, llm, [False, False], topic="derivatives")
    run_quiz(service, llm, [False], topic="vectors")

    topics = [item["topic"] for item in service.recommendations("student-1")]

    assert topics == ["derivatives", "vectors", "limits"]
    assert [item["topic"] for item in service.recommendations("student-1", limit=1)] == ["derivatives"]


def test_recommendations_are_per_student_and_filterable_by_course(env):
    service, llm, _ = env
    run_quiz(service, llm, [False] * 4, student="alice")
    run_quiz(service, llm, [False] * 4, course="physics", student="alice")

    assert service.recommendations("bob") == []
    assert {item["course_id"] for item in service.recommendations("alice")} == {"math", "physics"}
    assert {item["course_id"] for item in service.recommendations("alice", "physics")} == {"physics"}


def test_retrieval_failure_does_not_hide_a_recommendation(tmp_path):
    llm = ScriptedLLM([])
    retriever = RecordingRetriever()
    service = QuizService(create_session_factory(tmp_path / "learning.sqlite"), retriever, llm)
    run_quiz(service, llm, [False, False, False, False, True])
    retriever.fail = True  # the index goes down after the quiz was generated

    item = only(service.recommendations("student-1"))

    assert item["priority"] == "high"
    assert item["sources"] == []


def test_recommendations_endpoint_keeps_old_fields_and_adds_evidence(env):
    service, llm, _ = env
    for _ in range(3):
        run_quiz(service, llm, [False, False])
    app = FastAPI()
    app.include_router(create_quiz_router(service))
    client = TestClient(app)

    body = client.get("/students/student-1/recommendations").json()
    filtered = client.get("/students/student-1/recommendations", params={"course_id": "physics"}).json()

    assert body[0]["priority"] == "high"
    assert body[0]["course_id"] == "math"
    assert body[0]["topic"] == "derivatives"
    assert "recommendation" in body[0]
    assert body[0]["evidence"]["status"] == "consistently_low"
    assert body[0]["sources"]
    assert filtered == []
