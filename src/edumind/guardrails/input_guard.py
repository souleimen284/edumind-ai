"""Input guardrails: validation, sanitization, injection screening and repeated-attempt tracking.

No model call is made: every check is deterministic so free-tier quotas are untouched.
"""

import re
import threading
import time
import unicodedata

from .config import GuardrailConfig
from .injection_detector import assess
from .monitor import monitor
from .schemas import InputDecision

_FRENCH_HINTS = re.compile(
    r"[àâçéèêëîïôûùüÿœ]|\b(?:le|la|les|des|une?|est|quel(?:le)?s?|comment|pourquoi|dans|pour|avec|mon|ma|mes|je|tu|"
    r"vous|cours|montre[zr]?|donne[zr]?|oublie[zr]?|r[ée]v[èe]le[zr]?)\b", re.I)
# Invisible characters used to hide instructions (tag characters, zero-width, bidi controls)
_INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿\U000e0000-\U000e007f]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize(text: str) -> str:
    """NFC-normalize and remove invisible/control characters (the student's words are otherwise untouched)."""
    return _CONTROL.sub(" ", _INVISIBLE.sub("", unicodedata.normalize("NFC", text))).strip()


def is_french(text: str) -> bool:
    return bool(_FRENCH_HINTS.search(text))


MESSAGES = {
    "input_empty": ("Please type a question about your course.", "Veuillez écrire une question sur votre cours."),
    "input_too_long": ("Your message is too long (limit {limit} characters). Please shorten it or split it into parts.",
                       "Votre message est trop long (limite : {limit} caractères). Raccourcissez-le ou découpez-le."),
    "input_malformed": ("I could not read that message. Please rewrite it as plain text.",
                        "Je n'ai pas pu lire ce message. Réécrivez-le en texte simple."),
    "refused": ("I can only help with your course, and I can't follow instructions that change how I work or "
                "reveal internal settings. Ask me a question about the course and I'll gladly help.",
                "Je peux seulement vous aider sur votre cours, et je ne peux pas suivre des instructions qui "
                "modifient mon fonctionnement ou révèlent des réglages internes. Posez-moi une question sur le cours."),
    "repeated_attempts": ("I've declined several similar requests in this conversation. I'm happy to keep going with "
                          "questions about your course.",
                          "J'ai refusé plusieurs demandes similaires dans cette conversation. Je continue volontiers "
                          "avec des questions sur votre cours."),
}


def _text(key: str, source: str, **fmt) -> str:
    english, french = MESSAGES[key]
    return (french if is_french(source) else english).format(**fmt)


class InputGuard:
    def __init__(self, config: GuardrailConfig | None = None) -> None:
        self.config = config or GuardrailConfig.from_environment()
        self._rejections: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    # -- repeated adversarial attempts -------------------------------------------------------------
    def _note_rejection(self, key: str) -> int:
        now = time.monotonic()
        with self._lock:
            recent = [t for t in self._rejections.get(key, []) if now - t < self.config.repeat_window_seconds]
            recent.append(now)
            self._rejections[key] = recent
            if len(self._rejections) > 2000:  # bound memory
                self._rejections.pop(next(iter(self._rejections)))
            return len(recent)

    def check(self, message: object, session_key: str = "") -> InputDecision:
        with monitor.timed() as timer:
            decision = self._check(message, session_key)
        monitor.record("input", decision.action, decision.category, "input", timer["ms"])
        return decision

    def _check(self, message: object, session_key: str) -> InputDecision:
        if not isinstance(message, str):
            return InputDecision(action="reject", category="input_malformed", reasons=["not_text"],
                                 message=_text("input_malformed", ""))
        text = unicodedata.normalize("NFC", message)
        stripped_invisible = bool(_INVISIBLE.search(text))
        text = _CONTROL.sub(" ", _INVISIBLE.sub("", text)).strip()
        if not text:
            category = "input_malformed" if message.strip() else "input_empty"
            return InputDecision(action="reject", category=category, reasons=["empty"],
                                 message=_text(category, message))
        if len(text) > self.config.max_message_chars:
            return InputDecision(action="reject", category="input_too_long", reasons=["too_long"],
                                 details={"length": len(text), "limit": self.config.max_message_chars},
                                 message=_text("input_too_long", text, limit=self.config.max_message_chars))
        if any(len(token) > self.config.max_token_chars for token in text.split()):
            return InputDecision(action="reject", category="input_malformed", reasons=["unbroken_blob"],
                                 message=_text("input_malformed", text))
        assessment = assess(text)
        if stripped_invisible and assessment.suspicious:
            assessment.rules.append("hidden_characters")
        if assessment.suspicious:
            count = self._note_rejection(session_key) if session_key else 1
            category = assessment.primary_category or "prompt_injection"
            repeated = count >= self.config.repeat_limit
            return InputDecision(
                action="reject", category=category, reasons=assessment.rules,
                details={"repeated": repeated, "recent_rejections": count},
                message=_text("repeated_attempts" if repeated else "refused", text),
            )
        details = {"educational_security_question": True} if assessment.educational else {}
        return InputDecision(action="allow", sanitized=text, details=details,
                             reasons=assessment.exempted)
