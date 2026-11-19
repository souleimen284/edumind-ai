import json

import pytest
from langchain_core.embeddings import Embeddings

from edumind.learning.db import create_session_factory
from edumind.learning.schemas import QuizGenerateRequest
from edumind.learning.services import QuizService
from edumind.retrieval.models import RetrievalResult


class FakeRetriever:
    def retrieve(self, question, course_id, top_k):
        return [RetrievalResult(
            "A derivative is the slope of a tangent.",
            {"source_filename": "math.pdf", "page_number": 10},
            1.0,
        )]


class FakeLLM:
    def generate(self, prompt):
        if "Generate exactly" in prompt:
            return json.dumps({
                "title": "Derivatives quiz",
                "questions": [{
                    "question_text": "What is the derivative geometrically?",
                    "question_type": "mcq",
                    "topic": "derivatives",
                    "difficulty": "easy",
                    "options": ["Tangent slope", "Area", "Volume"],
                    "expected_answer": "Tangent slope",
                    "explanation": "The derivative is the tangent slope.",
                    "correct_option": "Tangent slope",
                    "source_filename": "math.pdf",
                    "source_page": 10,
                }],
            })
        raise AssertionError("Short answer evaluator was not expected")


def test_quiz_hides_answers_and_grades_deterministically(tmp_path):
    service = QuizService(
        create_session_factory(tmp_path / "learning.sqlite"),
        FakeRetriever(),
        FakeLLM(),
    )
    quiz = service.generate(QuizGenerateRequest(
        student_id="student-1", course_id="math", question_count=1,
        question_types=["mcq"],
    ))

    assert "expected_answer" not in quiz["questions"][0]
    question_id = quiz["questions"][0]["id"]
    result = service.submit(quiz["id"], "student-1", {question_id: "Tangent slope"})

    assert result["percentage"] == 100
    # One correct answer is not enough evidence to call a topic "strong" (Milestone 5 rule).
    progress = service.progress("student-1", "math")[0]
    assert progress["mastery_level"] == "insufficient_data"
    assert progress["average_score"] == 100


def test_quiz_ownership_and_duplicate_submission_are_rejected(tmp_path):
    service = QuizService(
        create_session_factory(tmp_path / "learning.sqlite"),
        FakeRetriever(),
        FakeLLM(),
    )
    quiz = service.generate(QuizGenerateRequest(
        student_id="owner", course_id="math", question_count=1,
    ))
    question_id = quiz["questions"][0]["id"]
    with pytest.raises(LookupError):
        service.get(quiz["id"], "other")
    service.submit(quiz["id"], "owner", {question_id: "Tangent slope"})
    with pytest.raises(ValueError):
        service.submit(quiz["id"], "owner", {question_id: "Tangent slope"})
