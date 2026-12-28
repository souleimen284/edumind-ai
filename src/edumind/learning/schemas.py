"""Validated quiz and evaluation schemas."""

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from edumind.rag.jsonutil import repair_latex

from .topics import normalize_true_false


QuestionType = Literal["mcq", "true_false", "short_answer"]
Difficulty = Literal["easy", "medium", "hard"]


_TYPE_ALIASES = {
    "multiple_choice": "mcq", "multiple_choice_question": "mcq", "qcm": "mcq", "choix_multiple": "mcq",
    "true_or_false": "true_false", "truefalse": "true_false", "vrai_faux": "true_false", "vrai_ou_faux": "true_false",
    "short": "short_answer", "open": "short_answer", "reponse_courte": "short_answer", "réponse_courte": "short_answer",
}


def _text(value: Any) -> Any:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return repair_latex(value) if isinstance(value, str) else value


def _loose(text: Any) -> str:
    return re.sub(r"[\s$]", "", str(text)).lower()


def option_named(answer: Any, options: list[str]) -> str | None:
    """The option an answer refers to: its text (ignoring spaces, case and $), or its letter ("B", "b)", "Option B")."""
    for option in options:
        if _loose(option) == _loose(answer):
            return option
    letter = re.fullmatch(r"\s*(?:option|réponse|reponse|choix|answer)?\s*\(?([A-Za-z])\s*[).:]?\s*", str(answer or ""), re.I)
    index = ord(letter.group(1).lower()) - 97 if letter else -1
    return options[index] if 0 <= index < len(options) else None


def _tidy_question(data: dict) -> dict:
    """Accept the harmless variations real models produce. Anything that changes the meaning still fails validation."""
    data = {**data}
    kind = re.sub(r"[\s/-]+", "_", str(data.get("question_type", "")).strip().lower())
    data["question_type"] = kind = _TYPE_ALIASES.get(kind, kind)
    if str(data.get("difficulty", "")).lower() not in ("easy", "medium", "hard"):
        data["difficulty"] = "medium"  # informative only: the quiz difficulty is the one that is stored
    if not str(data.get("topic") or "").strip():
        data["topic"] = "général"
    options = data.get("options") or []
    if isinstance(options, dict):
        options = list(options.values())
    data["options"] = [_text(option) for option in options] if isinstance(options, list) else options
    for key in ("question_text", "explanation", "expected_answer", "correct_option"):
        data[key] = _text(data.get(key))
    page = data.get("source_page")
    if isinstance(page, str) and (number := re.fullmatch(r"\s*(?:p\.?|page)?\s*(\d+)\s*", page, re.I)):
        data["source_page"] = int(number.group(1))
    if kind == "mcq" and all(isinstance(option, str) for option in data["options"]):
        expected = option_named(data["expected_answer"], data["options"])
        chosen = option_named(data["correct_option"] or data["expected_answer"], data["options"])
        data["correct_option"] = chosen or data["correct_option"]
        # Two different options named as the answer is a real contradiction: left for the quiz guard to reject.
        data["expected_answer"] = expected or data["expected_answer"] or chosen
    elif kind == "true_false":
        data["options"], data["correct_option"] = [], None
        data["expected_answer"] = normalize_true_false(data["expected_answer"] or "") or data["expected_answer"]
    elif kind == "short_answer":
        data["options"], data["correct_option"] = [], None
    return data


class GeneratedQuestion(BaseModel):
    question_text: str = Field(min_length=1)
    question_type: QuestionType
    topic: str = Field(min_length=1)
    difficulty: Difficulty
    options: list[str] = Field(default_factory=list)
    expected_answer: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    correct_option: str | None = None
    source_filename: str = Field(min_length=1)
    source_page: int = Field(gt=0)

    @model_validator(mode="before")
    @classmethod
    def tidy(cls, data: Any) -> Any:
        return _tidy_question(data) if isinstance(data, dict) else data

    @model_validator(mode="after")
    def validate_type(self):
        if self.question_type == "mcq":
            if len(self.options) < 2 or self.correct_option not in self.options:
                raise ValueError("MCQ questions require options and a valid correct_option")
        elif self.question_type == "true_false":
            if self.expected_answer.lower() not in {"true", "false"}:
                raise ValueError("True/False expected_answer must be true or false")
        elif self.options:
            raise ValueError("Short-answer questions cannot have options")
        return self


class GeneratedQuiz(BaseModel):
    title: str
    questions: list[GeneratedQuestion] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def unwrap(cls, data: Any) -> Any:
        if isinstance(data, dict) and "questions" not in data and isinstance(data.get("quiz"), (dict, list)):
            data = data["quiz"]
        if isinstance(data, list):
            data = {"questions": data}
        if isinstance(data, dict) and not str(data.get("title") or "").strip():
            data = {**data, "title": "Quiz"}
        return data


def describe_quiz_error(error: Exception) -> str:
    """Why a generated quiz was unusable, without quoting its content (it could reveal an answer)."""
    details = getattr(error, "errors", None)
    if not callable(details):
        return "the reply was not readable JSON"
    reasons = []
    for item in details(include_input=False, include_url=False)[:4]:
        path = [part for part in item["loc"] if part != "questions"]
        where = f"question {path[0] + 1}" if path and isinstance(path[0], int) else ""
        name = " ".join(str(part) for part in path[1 if where else 0:])
        reasons.append(" ".join(part for part in (where, name) if part) + f": {item['msg'].removeprefix('Value error, ')}")
    return "; ".join(reasons)


class ShortAnswerGrade(BaseModel):
    """What the LLM is allowed to decide when grading a short answer.

    Topic, maximum score, and correctness are deliberately absent: they come from
    the stored question and the configured passing threshold, not from the model.
    Out-of-range scores are rejected rather than clamped, so a score given on a
    different scale (for example 85/100) cannot silently become full marks.
    """

    score: float = Field(ge=0, le=10)
    feedback: str = ""
    missing_concepts: list[str] = Field(default_factory=list)


class QuizGenerateRequest(BaseModel):
    student_id: str = Field(min_length=1)
    course_id: str = Field(min_length=1)
    topic: str | None = None
    # None means "choose from the student's mastery" (see QuizService.choose_difficulty).
    difficulty: Difficulty | None = None
    question_count: int = Field(default=5, ge=1, le=50)
    question_types: list[QuestionType] = Field(default_factory=lambda: ["mcq"])


class MistakeRetryRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=4000)


class StudentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class StudyRequest(BaseModel):
    course_id: str = Field(min_length=1)
    topic: str = Field(min_length=1, max_length=300)


class QuizHintRequest(BaseModel):
    student_id: str = Field(min_length=1)


class QuizAnswerRequest(BaseModel):
    student_id: str = Field(min_length=1)
    answers: dict[str, str] = Field(min_length=1)
