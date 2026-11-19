"""Phase 0 tests: grading integrity and topic normalization."""

import json

import pytest

from edumind.learning.db import create_session_factory
from edumind.learning.schemas import QuizGenerateRequest
from edumind.learning.services import QuizService
from edumind.learning.topics import normalize_topic, normalize_true_false
from edumind.retrieval.models import RetrievalResult


class FakeRetriever:
    def retrieve(self, question, course_id, top_k):
        return [RetrievalResult(
            "A derivative is the slope of a tangent.",
            {"source_filename": "math.pdf", "page_number": 10},
            1.0,
        )]


class ScriptedLLM:
    """Returns a fixed quiz, then one scripted grade per short-answer grading call."""

    def __init__(self, questions, grades=()):
        self.questions = questions
        self.grades = list(grades)
        self.grading_prompts = []

    def generate(self, prompt):
        if "Generate exactly" in prompt:
            return json.dumps({"title": "Quiz", "questions": self.questions})
        self.grading_prompts.append(prompt)
        if not self.grades:
            raise AssertionError("Unexpected short-answer grading call")
        return json.dumps(self.grades.pop(0))


def question(text, question_type="mcq", topic="derivatives", **overrides):
    base = {
        "question_text": text,
        "question_type": question_type,
        "topic": topic,
        "difficulty": "easy",
        "options": [],
        "expected_answer": "Tangent slope",
        "explanation": "The derivative is the slope of the tangent line.",
        "correct_option": None,
        "source_filename": "math.pdf",
        "source_page": 10,
    }
    if question_type == "mcq":
        base.update(options=["Tangent slope", "Area", "Volume"], correct_option="Tangent slope")
    base.update(overrides)
    return base


def make_service(tmp_path, llm, passing_threshold=0.6):
    return QuizService(
        create_session_factory(tmp_path / "learning.sqlite"),
        FakeRetriever(),
        llm,
        passing_threshold=passing_threshold,
    )


def generate(service, count, topic=None, student_id="student-1"):
    return service.generate(QuizGenerateRequest(
        student_id=student_id, course_id="math", topic=topic, question_count=count,
        question_types=["mcq", "true_false", "short_answer"],
    ))


def ids_by_text(quiz):
    return {item["question_text"]: item["id"] for item in quiz["questions"]}


# --- normalization helpers -------------------------------------------------

def test_normalize_topic_collapses_case_and_whitespace_but_keeps_accents():
    assert normalize_topic("  Derivatives ") == "derivatives"
    assert normalize_topic("Calcul   INTÉGRAL") == "calcul intégral"
    with pytest.raises(ValueError):
        normalize_topic("   ")


def test_normalize_true_false_accepts_english_and_french():
    assert normalize_true_false(" TRUE ") == "true"
    assert normalize_true_false("Faux") == "false"
    assert normalize_true_false("maybe") is None


# --- objective grading -----------------------------------------------------

def test_mcq_grading_ignores_case_and_extra_spaces(tmp_path):
    service = make_service(tmp_path, ScriptedLLM([question("Q1")]))
    quiz = generate(service, 1)

    result = service.submit(quiz["id"], "student-1", {quiz["questions"][0]["id"]: "  tangent   SLOPE "})

    assert result["evaluations"][0]["is_correct"] is True
    assert result["percentage"] == 100


def test_true_false_grading_is_case_insensitive_and_accepts_french(tmp_path):
    llm = ScriptedLLM([
        question("TF1", "true_false", expected_answer="True"),
        question("TF2", "true_false", expected_answer="false"),
        question("TF3", "true_false", expected_answer="true"),
    ])
    service = make_service(tmp_path, llm)
    quiz = generate(service, 3)
    ids = ids_by_text(quiz)

    result = service.submit(quiz["id"], "student-1", {
        ids["TF1"]: " TRUE ", ids["TF2"]: "faux", ids["TF3"]: "false",
    })

    correctness = {item["question_id"]: item["is_correct"] for item in result["evaluations"]}
    assert correctness == {ids["TF1"]: True, ids["TF2"]: True, ids["TF3"]: False}
    assert all(item["max_score"] == 10 for item in result["evaluations"])


# --- short-answer grading --------------------------------------------------

def test_short_answer_ignores_llm_topic_max_score_and_verdict(tmp_path):
    llm = ScriptedLLM(
        [question("SA1", "short_answer")],
        grades=[{
            "score": 7, "max_score": 100, "is_correct": False, "topic": "something else",
            "feedback": "Mostly right.", "missing_concepts": ["tangent line"],
        }],
    )
    service = make_service(tmp_path, llm)
    quiz = generate(service, 1)

    result = service.submit(quiz["id"], "student-1", {quiz["questions"][0]["id"]: "the slope"})
    evaluation = result["evaluations"][0]

    assert evaluation["topic"] == "derivatives"
    assert evaluation["max_score"] == 10
    assert evaluation["score"] == 7
    assert evaluation["is_correct"] is True  # 7/10 >= 0.6, whatever the LLM said
    assert evaluation["missing_concepts"] == ["tangent line"]
    assert [row["topic"] for row in service.progress("student-1", "math")] == ["derivatives"]


def test_short_answer_correctness_follows_passing_threshold(tmp_path):
    grade = {"score": 5, "feedback": "Half right.", "missing_concepts": []}
    strict = make_service(tmp_path / "a", ScriptedLLM([question("SA1", "short_answer")], [grade]))
    lenient = make_service(
        tmp_path / "b", ScriptedLLM([question("SA1", "short_answer")], [grade]), passing_threshold=0.5
    )
    results = []
    for service in (strict, lenient):
        quiz = generate(service, 1)
        results.append(service.submit(quiz["id"], "student-1", {quiz["questions"][0]["id"]: "x"}))

    assert results[0]["evaluations"][0]["is_correct"] is False
    assert results[1]["evaluations"][0]["is_correct"] is True


def test_short_answer_grading_prompt_contains_rubric_and_reference(tmp_path):
    llm = ScriptedLLM(
        [question("SA1", "short_answer")],
        grades=[{"score": 10, "feedback": "Correct.", "missing_concepts": []}],
    )
    service = make_service(tmp_path, llm)
    quiz = generate(service, 1)
    service.submit(quiz["id"], "student-1", {quiz["questions"][0]["id"]: "slope of tangent"})

    prompt = llm.grading_prompts[0]
    assert "Rubric" in prompt
    assert "Reference answer: Tangent slope" in prompt
    assert "Student answer: slope of tangent" in prompt


def test_out_of_range_short_answer_score_is_rejected_and_nothing_is_saved(tmp_path):
    llm = ScriptedLLM(
        [question("SA1", "short_answer")],
        grades=[{"score": 85, "feedback": "Good.", "missing_concepts": []}],
    )
    service = make_service(tmp_path, llm)
    quiz = generate(service, 1)

    with pytest.raises(RuntimeError):
        service.submit(quiz["id"], "student-1", {quiz["questions"][0]["id"]: "the slope"})

    assert service.get(quiz["id"], "student-1")["status"] == "pending"
    assert service.progress("student-1") == []


def test_blank_short_answer_scores_zero_without_calling_the_llm(tmp_path):
    service = make_service(tmp_path, ScriptedLLM([question("SA1", "short_answer")]))
    quiz = generate(service, 1)

    result = service.submit(quiz["id"], "student-1", {quiz["questions"][0]["id"]: "   "})

    assert result["evaluations"][0]["score"] == 0
    assert result["evaluations"][0]["is_correct"] is False


# --- topic normalization and grouping --------------------------------------

def test_requested_topic_is_applied_to_every_question(tmp_path):
    llm = ScriptedLLM([
        question("Q1", topic="Derivatives"),
        question("Q2", topic="dérivée de fonctions"),
    ])
    service = make_service(tmp_path, llm)
    quiz = generate(service, 2, topic="  Derivatives ")

    assert quiz["topic"] == "derivatives"
    assert {item["topic"] for item in quiz["questions"]} == {"derivatives"}
    ids = ids_by_text(quiz)
    service.submit(quiz["id"], "student-1", {ids["Q1"]: "Tangent slope", ids["Q2"]: "Area"})

    progress = service.progress("student-1", "math")
    assert len(progress) == 1
    assert progress[0]["topic"] == "derivatives"
    assert progress[0]["attempts"] == 2


def test_llm_topic_labels_are_normalized_when_no_topic_is_requested(tmp_path):
    llm = ScriptedLLM([
        question("Q1", topic="Derivatives "),
        question("Q2", topic="DERIVATIVES"),
        question("Q3", topic="Limits"),
    ])
    service = make_service(tmp_path, llm)
    quiz = generate(service, 3)
    ids = ids_by_text(quiz)
    service.submit(quiz["id"], "student-1", {
        ids["Q1"]: "Tangent slope", ids["Q2"]: "Tangent slope", ids["Q3"]: "Area",
    })

    progress = {row["topic"]: row for row in service.progress("student-1", "math")}
    assert set(progress) == {"derivatives", "limits"}
    assert progress["derivatives"]["attempts"] == 2
    assert progress["derivatives"]["average_score"] == 100
    assert progress["limits"]["average_score"] == 0


def test_invalid_passing_threshold_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        make_service(tmp_path, ScriptedLLM([]), passing_threshold=0)
