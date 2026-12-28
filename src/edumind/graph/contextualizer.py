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


# Words that make a message depend on earlier turns, or that point at a non-question intent. Messages that
# contain none of them and look like a course question are classified/used as they are, saving model calls.
REFERENCE_WORDS = {
    "it", "this", "that", "they", "them", "those", "these", "there", "previous", "above", "same", "again",
    "cela", "ça", "ca", "celui", "celle", "ceux", "il", "elle", "ils", "elles", "précédent", "precedent",
    "même", "meme", "encore", "also", "aussi", "more", "plus", "other", "autre", "autres", "former", "latter",
}
OTHER_INTENT_STEMS = (
    "quiz", "qcm", "summar", "résum", "resum", "compar", "différence", "difference", "simpl", "clarif",
    "recommend", "recommand", "progress", "progrès", "how am i", "wrong", "incorrect", "erreur", "faux",
    "review", "révis", "revis", "exercice", "exercise", "hello", "bonjour", "thank", "merci",
)
QUESTION_WORDS = {
    "what", "how", "why", "when", "which", "who", "explain", "define", "calculate", "compute", "solve", "find",
    "qu", "quel", "quelle", "quels", "quelles", "comment", "pourquoi", "quand", "qui", "expliquer", "explique",
    "définir", "définis", "calcule", "calculer", "résous", "resous", "donne", "démontre", "montre", "trouve",
    "résoudre", "resoudre", "déterminer", "determiner", "détermine", "determine", "démontrer", "demontrer", "montrer",
    "trouver", "définir", "étudier", "etudier", "étudie", "etudie", "tracer", "vérifier", "verifier", "écrire", "ecrire",
    "développer", "developper", "factoriser", "dériver", "deriver", "intégrer", "integrer", "prove", "show", "evaluate",
}

# An equation, inequality, power or LaTeX formula: "z² - 2z + 5 = 0", "$f(x)=x^3$", "3x + 1 < 7". A real model once
# took such an exercise for small talk and solved it directly, without the course and without hints.
MATH_EXPRESSION = re.compile(
    r"\$[^$]+\$|\\(?:frac|sqrt|int|lim|sum)(?![a-zA-Z])|[a-zA-Z]\s*(?:\^\s*\w|[²³])|\b[a-zA-Z]\s*\([a-zA-Z0-9]+\)\s*="
    r"|[\w)²³]\s*[=<>≤≥]\s*[-+]?[\w(]"
)


# Messages about the student or the conversation itself (their name, what was said before) are not course
# questions: they go to the conversational reply, which sees the history, never to retrieval.
PERSONAL_PATTERNS = re.compile(
    r"\b(my name|mon nom|mon pr[ée]nom|je m'appelle|je m’appelle|comment je m'appelle|comment je m’appelle|"
    r"who am i|qui suis[- ]je|what did i (say|tell|ask)|qu'est[- ]ce que j'ai (dit|demand[ée])|"
    r"qu’est[- ]ce que j’ai (dit|demand[ée])|do you remember|te souviens|tu te rappelles|"
    r"my (first|last|previous) (question|message)|ma (premi[eè]re|derni[eè]re|pr[ée]c[ée]dente) question)\b",
    re.IGNORECASE,
)


def is_personal_message(text: str) -> bool:
    return bool(PERSONAL_PATTERNS.search(text))


# "Who are you?" is about the tutor, not the course. Searching the book for it gives the model irrelevant
# passages and no identity, and it then introduced itself as another product.
IDENTITY_PATTERNS = re.compile(
    r"^\W*(?:(?:hi|hey|hello|bonjour|salut|so|and|et|but|mais)\W+)?"
    r"(?:who (?:are|r) (?:you|u)|what(?: are|'s| is|’s) (?:you|u|your name)|what model are (?:you|u)|"
    r"are (?:you|u) (?:chat ?gpt|gemini|an? (?:ai|bot|robot|human))|"
    r"(?:qui|tu) es[- ](?:tu|qui)|t'es qui|t’es qui|qui [êe]tes[- ]vous|vous [êe]tes qui|"
    r"(?:es[- ]tu|tu es|[êe]tes[- ]vous) (?:chat ?gpt|gemini|une? (?:ia|robot|humain))|"
    r"comment (?:tu t'appelles|tu t’appelles|t'appelles[- ]tu|t’appelles[- ]tu|vous appelez[- ]vous))"
    r"(?: (?:really|exactly|vraiment|exactement|now|please|stp|svp))?\W*$",
    re.IGNORECASE,
)


def is_identity_question(text: str) -> bool:
    return bool(IDENTITY_PATTERNS.match(text))


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower(), flags=re.UNICODE)


def looks_standalone(question: str) -> bool:
    """True when the message can be searched as written: long enough and no reference to earlier turns."""
    words = _words(question)
    return len(words) >= 4 and not any(word in REFERENCE_WORDS for word in words)


def is_exercise(question: str) -> bool:
    lowered = question.lower()
    return bool(MATH_EXPRESSION.search(question)) and not any(stem in lowered for stem in ("quiz", "qcm"))


def is_obvious_course_question(question: str) -> bool:
    lowered = question.lower()
    if not looks_standalone(question) or any(stem in lowered for stem in OTHER_INTENT_STEMS):
        return False
    words = _words(question)
    return any(word in QUESTION_WORDS for word in words[:2])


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
        if is_personal_message(question) or is_identity_question(question):
            return "GENERAL"
        if is_exercise(question) or is_obvious_course_question(question):
            return "QUESTION"  # no model call: clear, self-contained course question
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
        if len(messages) <= 1 or looks_standalone(question):
            return question  # nothing to resolve: skip the rewrite call
        try:
            rewritten = str(
                _parse_json(self.llm.generate(contextualization_prompt(messages, question))).get(
                    "standalone_question", ""
                )
            ).strip()
            return rewritten or question
        except (json.JSONDecodeError, KeyError, TypeError, ValueError, RuntimeError):
            return question
