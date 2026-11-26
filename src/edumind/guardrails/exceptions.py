"""Guardrail exceptions. Provider failures are NOT guardrail errors: they stay RuntimeError/LLMError."""


class GuardrailError(Exception):
    """Base class for guardrail failures that should reach the caller as a controlled rejection."""

    def __init__(self, message: str, category: str = "guardrail") -> None:
        super().__init__(message)
        self.category = category


class QuizValidationError(GuardrailError, ValueError):
    """A generated quiz stayed invalid after the allowed regeneration. ValueError keeps the API's HTTP 422."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("Generated quiz failed validation: " + "; ".join(problems), "quiz_invalid")
        self.problems = problems
