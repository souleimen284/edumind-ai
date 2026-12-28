"""Public API request and response models."""

from pydantic import BaseModel, Field


class ConversationCreateRequest(BaseModel):
    course_id: str = Field(min_length=1)


class ConversationCreateResponse(BaseModel):
    conversation_id: str
    course_id: str


class MessageRequest(BaseModel):
    course_id: str = Field(min_length=1)
    message: str = Field(min_length=1)
    # Optional: with a student_id the tutor adapts to that student's learning profile.
    student_id: str | None = None
    # Hint mode: 1 = small hint for this question, 2 = bigger hint, 3 = full solution of the same exercise.
    help_level: int | None = Field(default=None, ge=1, le=3)


class TutorMessageResponse(BaseModel):
    conversation_id: str
    answer: str
    sources: list[dict]
    insufficient_context: bool
    # How the answer was adapted to the student (None when no student_id was given).
    personalization: dict | None = None
    # Guardrail outcome: status ok|warning|rejected|failed, category, notes (codes), retries. Never hidden rules.
    guardrail: dict | None = None
    # Hint mode only: {"level": 1|2|3}, the help given so far for the current exercise.
    hint: dict | None = None


class HistoryResponse(BaseModel):
    conversation_id: str
    messages: list[dict[str, str]]
