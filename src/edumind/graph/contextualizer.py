"""Conversation-aware intent and question contextualization."""

import json
import re
from typing import Any

from edumind.rag.providers import LLMProvider

from .prompts import contextualization_prompt, intent_prompt
from .state import Intent


# Messages that are only a greeting or thanks need no model call to be classified.
PLAIN_GREETINGS = {
    "hi", "hello", "hey", "hello there", "bonjour", "bonsoir", "salut", "coucou",
    "thanks", "thank you", "thx", "merci", "merci beaucoup",
}


def is_plain_greeting(text: str) -> bool:
    return re.sub(r"[^\w\s]", "", text.lower(), flags=re.UNICODE).strip() in PLAIN_GREETINGS


VALID_INTENTS = {
    "QUESTION", "FOLLOW_UP", "SUMMARIZE", "COMPARE", "CLARIFY", "GENERAL",
    "GENERATE_QUIZ", "GET_PROGRESS", "GET_RECOMMENDATIONS", "EXPLAIN_WRONG_ANSWER",
}


def _parse_json(raw: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
    return json.loads(cleaned)


class ConversationContextualizer:
    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm

    def classify(self, messages: list[object], question: str) -> Intent:
        if is_plain_greeting(question):
            return "GENERAL"
        try:
            intent = str(_parse_json(self.llm.generate(intent_prompt(messages))).get("intent", "")).upper()
            if intent in VALID_INTENTS:
                return intent  # type: ignore[return-value]
        except (json.JSONDecodeError, KeyError, TypeError, ValueError, RuntimeError):
            pass
        lowered = question.lower()
        if not question.strip():
            return "GENERAL"
        if any(word in lowered for word in ("hello", "hi", "bonjour", "thanks", "thank you")):
            return "GENERAL"
        if any(word in lowered for word in ("summarize", "summary", "résume", "resume")):
            return "SUMMARIZE"
        if "compare" in lowered or "difference" in lowered:
            return "COMPARE"
        if any(word in lowered for word in ("simpler", "clarify", "explain simply")):
            return "CLARIFY"
        if "quiz" in lowered or "questions" in lowered:
            return "GENERATE_QUIZ"
        if "recommend" in lowered or "what should i review" in lowered:
            return "GET_RECOMMENDATIONS"
        if "how am i doing" in lowered or "progress" in lowered:
            return "GET_PROGRESS"
        if "wrong answer" in lowered or "incorrect answer" in lowered:
            return "EXPLAIN_WRONG_ANSWER"
        return "FOLLOW_UP" if len(messages) > 1 and len(question.split()) < 8 else "QUESTION"

    def rewrite(self, messages: list[object], question: str) -> str:
        if len(messages) <= 1:
            return question
        try:
            rewritten = str(
                _parse_json(self.llm.generate(contextualization_prompt(messages, question))).get(
                    "standalone_question", ""
                )
            ).strip()
            return rewritten or question
        except (json.JSONDecodeError, KeyError, TypeError, ValueError, RuntimeError):
            return question
