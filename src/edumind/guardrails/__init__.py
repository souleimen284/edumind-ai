"""EduMind guardrails layer: deterministic input, context, citation, math, output and quiz validation.

See docs/guardrails.md. Every guard returns a typed result (``GuardResult`` subclasses) and records metadata-only
metrics in ``monitor``; none makes a model call.
"""

from .citation_validator import CitationReport, validate_citations
from .config import GuardrailConfig
from .context_guard import ContextGuard, ContextReport
from .exceptions import GuardrailError, QuizValidationError
from .injection_detector import InjectionAssessment, assess
from .input_guard import InputGuard
from .monitor import GuardrailMonitor, monitor
from .output_guard import OutputGuard, OutputReport, redact_secrets, screen_plain
from .prompting import wrap_history, wrap_untrusted_context
from .quiz_guard import QuizReport, validate_quiz
from .schemas import GuardResult, InputDecision, TutorReply

__all__ = [
    "CitationReport", "ContextGuard", "ContextReport", "GuardResult", "GuardrailConfig", "GuardrailError",
    "GuardrailMonitor", "InjectionAssessment", "InputDecision", "InputGuard", "OutputGuard", "OutputReport",
    "QuizReport", "QuizValidationError", "TutorReply", "assess", "monitor", "redact_secrets", "screen_plain",
    "validate_citations", "validate_quiz", "wrap_history", "wrap_untrusted_context",
]
