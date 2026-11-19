"""Validated quiz and evaluation schemas."""

from typing import Literal

from pydantic import BaseModel, Field, model_validator


QuestionType = Literal["mcq", "true_false", "short_answer"]
Difficulty = Literal["easy", "medium", "hard"]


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


class QuizAnswerRequest(BaseModel):
    student_id: str = Field(min_length=1)
    answers: dict[str, str] = Field(min_length=1)
