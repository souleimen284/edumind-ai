"""Typed results shared by every guard. Categories are kept separate on purpose:

* input_*, prompt_injection, prompt_extraction, policy_override, secret_request  -> the message was refused
* insufficient_context   -> the course material does not answer the question
* invalid_retrieval      -> retrieved data was unusable (no provenance, empty, or contained instructions)
* unverified_math        -> an answer is delivered, but formulas/pages could not be verified
* invalid_citation       -> cited pages that were not retrieved, or a missing citation
* invalid_output         -> the model reply was empty, malformed or unsafe
* quiz_invalid           -> a generated quiz question failed validation
LLM provider failures (quota, key, timeout) are not guardrail categories: they raise LLMError.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Action = Literal["allow", "warn", "reject", "retry"]

REJECTION_CATEGORIES = (
    "input_empty", "input_too_long", "input_malformed", "prompt_injection", "prompt_extraction",
    "policy_override", "secret_request", "repeated_attempts",
)


class GuardResult(BaseModel):
    """Explicit outcome of one validation."""

    guard: str
    action: Action = "allow"
    category: str | None = None
    reasons: list[str] = Field(default_factory=list)   # rule names / short codes, never user text
    details: dict[str, Any] = Field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.action in ("allow", "warn")


class InputDecision(GuardResult):
    guard: str = "input"
    sanitized: str = ""
    message: str = ""        # polite text to show when rejected


class Provenance(BaseModel):
    filename: str = Field(min_length=1)
    page_number: int = Field(gt=0)


class TutorReply(BaseModel):
    """Structured reply expected from the tutoring model."""

    answer: str
    insufficient_context: bool = False
    cited_pages: list[int] = Field(default_factory=list)

    @field_validator("answer")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("answer must not be empty")
        return value

    @field_validator("cited_pages", mode="before")
    @classmethod
    def _pages(cls, value: Any) -> list[int]:
        if value in (None, ""):
            return []
        if not isinstance(value, list):
            value = [value]
        return [int(str(p).strip()) for p in value if str(p).strip().isdigit()]
