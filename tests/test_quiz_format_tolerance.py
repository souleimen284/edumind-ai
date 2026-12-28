"""Real models vary the quiz format. Harmless variations are accepted; real contradictions still fail."""

import json

import pytest
from pydantic import ValidationError

from edumind.learning.db import create_session_factory
from edumind.learning.schemas import GeneratedQuestion, GeneratedQuiz, QuizGenerateRequest
from edumind.learning.services import QuizService
from edumind.math.quiz import _same
from tests.test_learning import FakeRetriever

BASE = {"question_text": "Quelle est la dérivée de $x^2$ ?", "question_type": "mcq", "topic": "dérivées", "difficulty": "easy",
        "options": ["$x$", "$2x$", "$x^2$"], "expected_answer": "$2x$", "correct_option": "$2x$",
        "explanation": "On applique la règle des puissances.", "source_filename": "math.pdf", "source_page": 10}


def question(**changes):
    return GeneratedQuestion.model_validate({**BASE, **changes})


@pytest.mark.parametrize("answer", ["B", "b", "B)", "(b)", "Option B", "2x", "$ 2x $"])
def test_an_option_given_by_letter_or_loosely_becomes_its_full_text(answer):
    q = question(correct_option=answer, expected_answer=answer)
    assert (q.correct_option, q.expected_answer) == ("$2x$", "$2x$")


def test_other_harmless_variations():
    assert question(correct_option=None).correct_option == "$2x$"
    assert question(options={"A": "$x$", "B": "$2x$"}, correct_option="B").options == ["$x$", "$2x$"]
    assert question(options=[1, 2, 3], correct_option=2, expected_answer=2).correct_option == "2"
    assert question(question_type="QCM", difficulty="facile", topic=None, source_page="p. 10").source_page == 10
    for value in ("Vrai", "TRUE", True):
        q = question(question_type="true/false", options=["Vrai", "Faux"], expected_answer=value, correct_option="Vrai")
        assert (q.question_type, q.expected_answer, q.options, q.correct_option) == ("true_false", "true", [], None)
    assert question(question_type="short answer", options=None, correct_option="").options == []


@pytest.mark.parametrize("changes", [
    {"correct_option": "$3x$"}, {"correct_option": "F"}, {"options": ["$2x$"]}, {"source_page": None}, {"question_type": "essay"},
    {"question_type": "true_false", "expected_answer": "peut-être"}, {"question_text": ""}, {"source_filename": None},
])
def test_unusable_questions_are_still_rejected(changes):
    with pytest.raises(ValidationError):
        question(**changes)


def test_two_different_answers_are_not_silently_merged():
    q = question(correct_option="A", expected_answer="$2x$")
    assert (q.correct_option, q.expected_answer) == ("$x$", "$2x$")  # the quiz guard rejects this mismatch


def test_the_quiz_wrapper_may_vary():
    for payload in ([BASE], {"quiz": {"questions": [BASE]}}, {"questions": [BASE], "title": None}):
        assert GeneratedQuiz.model_validate(payload).title == "Quiz"


def test_a_solver_may_answer_with_a_letter_or_in_french():
    assert _same(question(), "B") is True and _same(question(), "A") is False
    true_false = question(question_type="true_false", expected_answer="true")
    assert _same(true_false, "Vrai") is True and _same(true_false, "Faux") is False and _same(true_false, "?") is None


class QuizLLM:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def generate(self, prompt):
        self.prompts.append(prompt)
        return self.replies.pop(0)


def test_the_reason_reaches_the_model_and_the_user_without_revealing_answers(tmp_path):
    bad = json.dumps({"title": "Q", "questions": [{**BASE, "correct_option": "SECRET", "expected_answer": "SECRET"}]})
    llm = QuizLLM(bad, bad)
    service = QuizService(create_session_factory(tmp_path / "l.sqlite"), FakeRetriever(), llm)
    with pytest.raises(RuntimeError, match=r"invalid quiz \(question 1: MCQ questions require") as caught:
        service.generate(QuizGenerateRequest(student_id="s", course_id="math", question_count=1))
    assert "question 1: MCQ questions require" in llm.prompts[1]
    assert "SECRET" not in str(caught.value) and "$2x$" not in str(caught.value)


def test_a_quiz_answered_by_letters_works_end_to_end(tmp_path):
    llm = QuizLLM(json.dumps({"title": "Q", "questions": [{**BASE, "correct_option": "B", "expected_answer": "B"}]}))
    service = QuizService(create_session_factory(tmp_path / "l.sqlite"), FakeRetriever(), llm)
    quiz = service.generate(QuizGenerateRequest(student_id="s", course_id="math", question_count=1))
    result = service.submit(quiz["id"], "s", {quiz["questions"][0]["id"]: "$2x$"})
    assert result["percentage"] == 100
