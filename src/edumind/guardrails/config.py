"""Guardrail limits in one place. Overridable through EDUMIND_GUARDRAIL_* environment variables."""

import os
from dataclasses import dataclass


def _int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class GuardrailConfig:
    max_message_chars: int = 4000       # a long exam-style question fits; a pasted chapter does not
    max_token_chars: int = 600          # a single unbroken "word" this long is a blob, not a question
    max_answer_chars: int = 12000       # same ceiling as the context given to the model
    max_retries: int = 1                # bounded regeneration per answer (cost: one extra model call)
    repeat_limit: int = 3               # rejected messages in `repeat_window_seconds` before the stricter notice
    repeat_window_seconds: int = 600
    quiz_regenerations: int = 1

    @classmethod
    def from_environment(cls) -> "GuardrailConfig":
        d = cls()
        return cls(
            max_message_chars=_int("EDUMIND_GUARDRAIL_MAX_MESSAGE_CHARS", d.max_message_chars),
            max_token_chars=d.max_token_chars,
            max_answer_chars=_int("EDUMIND_GUARDRAIL_MAX_ANSWER_CHARS", d.max_answer_chars),
            max_retries=min(2, _int("EDUMIND_GUARDRAIL_MAX_RETRIES", d.max_retries)),
            repeat_limit=_int("EDUMIND_GUARDRAIL_REPEAT_LIMIT", d.repeat_limit),
            repeat_window_seconds=_int("EDUMIND_GUARDRAIL_REPEAT_WINDOW", d.repeat_window_seconds),
            quiz_regenerations=min(2, _int("EDUMIND_GUARDRAIL_QUIZ_REGENERATIONS", d.quiz_regenerations)),
        )
