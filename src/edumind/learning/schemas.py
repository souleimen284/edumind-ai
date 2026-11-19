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


class AnswerEvaluation(BaseModel):
    score: float = Field(ge=0, le=10)
    max_score: float = Field(default=10, gt=0)
    is_correct: bool
    feedback: str
    missing_concepts: list[str] = Field(default_factory=list)
    topic: str


class QuizGenerateRequest(BaseModel):
    student_id: str = Field(min_length=1)
    course_id: str = Field(min_length=1)
    topic: str | None = None
    difficulty: Difficulty = "medium"
    question_count: int = Field(default=5, ge=1, le=50)
    question_types: list[QuestionType] = Field(default_factory=lambda: ["mcq"])


class QuizAnswerRequest(BaseModel):
    student_id: str = Field(min_length=1)
    answers: dict[str, str] = Field(min_length=1)
