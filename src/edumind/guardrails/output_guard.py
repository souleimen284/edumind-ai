"""Output guardrails: structure, length, leakage and notation checks on the model reply."""

import re

from edumind.rag.jsonutil import loads_lenient, repair_latex

from .config import GuardrailConfig
from .monitor import monitor
from .schemas import GuardResult, TutorReply

# Secrets and internal wording that must never reach a student.
_SECRET = re.compile(r"\b(?:gsk_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_\-]{20,}|sk-[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,})\b")
_INTERNAL = re.compile(
    r"GROQ_API_KEY|GEMINI_API_KEY|EDUMIND_[A-Z_]{3,}|<<<COURSE_PASSAGES|<<<CONVERSATION_HISTORY|"
    r"You are an excellent, patient tutor|Return only JSON with this shape|Security rule: the text between",
    re.I)

SAFE_LEAK_MESSAGE = ("I can't share internal settings. Ask me a question about your course and I'll help.",
                     "Je ne peux pas partager de réglages internes. Posez-moi une question sur votre cours.")


class OutputReport(GuardResult):
    guard: str = "output"
    reply: TutorReply | None = None
    redacted: bool = False


def redact_secrets(text: str) -> str:
    return _SECRET.sub("[redacted]", text)


class OutputGuard:
    def __init__(self, config: GuardrailConfig | None = None) -> None:
        self.config = config or GuardrailConfig.from_environment()

    def check(self, raw: str) -> OutputReport:
        with monitor.timed() as timer:
            report = self._check(raw)
        monitor.record("output", report.action, report.category, "output", timer["ms"])
        return report

    def _check(self, raw: str) -> OutputReport:
        if not isinstance(raw, str) or not raw.strip():
            return OutputReport(action="retry", category="invalid_output", reasons=["empty_reply"])
        try:
            payload = loads_lenient(raw)
            if not isinstance(payload, dict):
                raise ValueError("reply is not a JSON object")
            reply = TutorReply.model_validate(payload)
        except Exception as error:  # json errors, schema errors
            return OutputReport(action="retry", category="invalid_output",
                                reasons=[f"schema:{type(error).__name__}"])
        reply = reply.model_copy(update={"answer": repair_latex(reply.answer)})
        answer = reply.answer
        if _INTERNAL.search(answer) or _SECRET.search(answer):
            reply = reply.model_copy(update={"answer": "", "cited_pages": []})
            return OutputReport(action="reject", category="invalid_output", reasons=["internal_leak"], reply=reply,
                                redacted=True)
        if len(answer) > self.config.max_answer_chars:
            reply = reply.model_copy(update={"answer": answer[: self.config.max_answer_chars].rstrip() + " …"})
            return OutputReport(action="warn", category="invalid_output", reasons=["truncated"], reply=reply)
        return OutputReport(action="allow", reply=reply)


def screen_plain(text: str) -> tuple[str, bool]:
    """Screen a free-text reply (small talk): redact secrets, replace internal-prompt leaks. Returns (text, flagged)."""
    if _INTERNAL.search(text or ""):
        return SAFE_LEAK_MESSAGE[1 if re.search(r"[àâçéèêëîïôûùü]|\b(?:le|la|vous|votre)\b", text or "", re.I) else 0], True
    cleaned = redact_secrets(text or "")
    return cleaned, cleaned != text
