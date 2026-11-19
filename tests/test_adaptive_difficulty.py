"""Phase 2 tests: exercise difficulty follows the student's demonstrated mastery."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from edumind.api.quizzes import create_quiz_router
from edumind.learning.analytics import DIFFICULTY_GUIDE, difficulty_for_level, difficulty_for_score
from edumind.learning.db import create_session_factory
from edumind.learning.schemas import QuizGenerateRequest
from edumind.learning.services import QuizService
from tests.test_grading import FakeRetriever, ScriptedLLM, question
from tests.test_profile import run_quiz


class RecordingLLM(ScriptedLLM):
    def __init__(self):
        super().__init__([])
        self.generation_prompts = []

    def generate(self, prompt):
        if "Generate exactly" in prompt:
            self.generation_prompts.append(prompt)
        return super().generate(prompt)


@pytest.fixture
def env(tmp_path):
    llm = RecordingLLM()
    service = QuizService(create_session_factory(tmp_path / "learning.sqlite"), FakeRetriever(), llm)
    return service, llm


_counter = {"n": 0}


def new_quiz(service, llm, topic="derivatives", difficulty=None, student="student-1", course="math"):
    _counter["n"] += 1
    llm.questions = [question(f"adaptive question {_counter['n']}-{i}") for i in range(2)]
    return service.generate(QuizGenerateRequest(
        student_id=student, course_id=course, topic=topic, difficulty=difficulty, question_count=2,
    ))


# --- mapping ---------------------------------------------------------------

@pytest.mark.parametrize("level, expected", [
    ("weak", "easy"), ("needs_practice", "easy"), ("insufficient_data", "easy"),
    ("developing", "medium"), ("strong", "hard"),
])
def test_difficulty_for_level(level, expected):
    assert difficulty_for_level(level) == expected


@pytest.mark.parametrize("score, expected", [
    (0, "easy"), (59.9, "easy"), (60, "medium"), (79.9, "medium"), (80, "hard"), (100, "hard"),
])
def test_difficulty_for_score_boundaries(score, expected):
    assert difficulty_for_score(score) == expected


# --- topic quizzes ---------------------------------------------------------

def test_new_student_starts_with_foundational_questions(env):
    service, llm = env

    quiz = new_quiz(service, llm)

    assert quiz["difficulty"] == "easy"
    assert quiz["adaptive_difficulty"] is True
    assert "insufficient_data" in quiz["difficulty_reason"]
    assert DIFFICULTY_GUIDE["easy"] in llm.generation_prompts[-1]


def test_low_mastery_gets_easy_exercises(env):
    service, llm = env
    for _ in range(3):
        run_quiz(service, llm, [False, False])

    quiz = new_quiz(service, llm)

    assert quiz["difficulty"] == "easy"
    assert "weak" in quiz["difficulty_reason"]


def test_medium_mastery_gets_intermediate_exercises(env):
    service, llm = env
    run_quiz(service, llm, [True, True, True, True, False])  # 71% -> developing

    quiz = new_quiz(service, llm)

    assert quiz["difficulty"] == "medium"
    assert DIFFICULTY_GUIDE["medium"] in llm.generation_prompts[-1]


def test_high_mastery_gets_advanced_exercises_and_everything_is_stored(env):
    service, llm = env
    run_quiz(service, llm, [True] * 5)
    run_quiz(service, llm, [True] * 5)

    quiz = new_quiz(service, llm)
    stored = service.get(quiz["id"], "student-1")

    assert quiz["difficulty"] == "hard"
    assert DIFFICULTY_GUIDE["hard"] in llm.generation_prompts[-1]
    assert stored["difficulty"] == "hard"
    assert {item["difficulty"] for item in stored["questions"]} == {"hard"}


def test_difficulty_rises_as_the_student_improves(env):
    service, llm = env
    first = new_quiz(service, llm)
    run_quiz(service, llm, [True] * 5)
    run_quiz(service, llm, [True] * 5)
    later = new_quiz(service, llm)

    assert (first["difficulty"], later["difficulty"]) == ("easy", "hard")


def test_explicit_difficulty_always_wins(env):
    service, llm = env
    run_quiz(service, llm, [True] * 5)
    run_quiz(service, llm, [True] * 5)

    quiz = new_quiz(service, llm, difficulty="easy")

    assert quiz["difficulty"] == "easy"
    assert quiz["adaptive_difficulty"] is False
    assert "explicitly" in quiz["difficulty_reason"]


def test_topic_name_is_normalized_when_looking_up_mastery(env):
    service, llm = env
    run_quiz(service, llm, [True] * 5)
    run_quiz(service, llm, [True] * 5)

    assert new_quiz(service, llm, topic="  Derivatives ")["difficulty"] == "hard"


def test_other_students_history_does_not_leak(env):
    service, llm = env
    run_quiz(service, llm, [True] * 5, student="alice")
    run_quiz(service, llm, [True] * 5, student="alice")

    assert new_quiz(service, llm, student="bob")["difficulty"] == "easy"
    assert new_quiz(service, llm, student="alice")["difficulty"] == "hard"


def test_mastery_in_another_topic_or_course_does_not_apply(env):
    service, llm = env
    run_quiz(service, llm, [True] * 5, topic="limits")
    run_quiz(service, llm, [True] * 5, topic="limits")
    run_quiz(service, llm, [True] * 5, course="physics")
    run_quiz(service, llm, [True] * 5, course="physics")

    assert new_quiz(service, llm, topic="derivatives")["difficulty"] == "easy"


# --- course-wide quizzes (no topic) -----------------------------------------

def test_course_quiz_with_no_history_is_easy(env):
    service, llm = env

    quiz = new_quiz(service, llm, topic=None)

    assert quiz["difficulty"] == "easy"
    assert "no reliable history" in quiz["difficulty_reason"]


def test_course_quiz_uses_average_mastery_of_assessed_topics_only(env):
    service, llm = env
    run_quiz(service, llm, [True] * 5, topic="limits")
    run_quiz(service, llm, [True] * 5, topic="limits")
    run_quiz(service, llm, [False], topic="derivatives")  # too little data: ignored

    assert new_quiz(service, llm, topic=None)["difficulty"] == "hard"


def test_course_quiz_for_a_struggling_student_is_easy(env):
    service, llm = env
    for _ in range(3):
        run_quiz(service, llm, [False, False])

    assert new_quiz(service, llm, topic=None)["difficulty"] == "easy"


# --- API ---------------------------------------------------------------------

def test_api_difficulty_is_optional_and_validated(env):
    service, llm = env
    llm.questions = [question("api question 1"), question("api question 2")]
    app = FastAPI()
    app.include_router(create_quiz_router(service))
    client = TestClient(app)
    payload = {"student_id": "student-1", "course_id": "math", "question_count": 2}

    adaptive = client.post("/quizzes/generate", json=payload)
    explicit = client.post("/quizzes/generate", json={**payload, "difficulty": "hard"})
    invalid = client.post("/quizzes/generate", json={**payload, "difficulty": "extreme"})

    assert adaptive.status_code == 200
    assert adaptive.json()["adaptive_difficulty"] is True
    assert adaptive.json()["difficulty"] == "easy"
    assert explicit.json()["difficulty"] == "hard"
    assert invalid.status_code == 422
