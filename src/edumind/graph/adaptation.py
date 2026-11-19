"""How the tutor adapts its explanations to a student's demonstrated mastery.

Pure functions, no graph and no database: given the student's per-topic summaries and the
question being answered, pick the topic in focus and the teaching style to use.
"""

import re

from edumind.learning.topics import normalize_text

FOUNDATIONAL = "foundational"
STANDARD = "standard"
ADVANCED = "advanced"

STYLE_BY_LEVEL = {"weak": FOUNDATIONAL, "needs_practice": FOUNDATIONAL, "developing": STANDARD, "strong": ADVANCED}

_STYLE_INSTRUCTIONS = {
    FOUNDATIONAL: (
        "Explain step by step from first principles. Recall the prerequisite ideas first, use "
        "simple wording and one fully worked, simple example, and end with a one-line check "
        "question the student can answer."
    ),
    STANDARD: (
        "Give a clear explanation with one worked example, then offer a short practice question."
    ),
    ADVANCED: (
        "Be concise and skip the basics. Focus on why the method works, edge cases, and an "
        "application or extension problem that combines several ideas."
    ),
}

_STATUS_NOTES = {
    "regressing": "Their recent results on this topic have dropped, so check understanding as you go.",
    "consistently_low": "Their results on this topic have been low every time, so be patient and encouraging.",
    "improving": "Their results on this topic are improving; acknowledge the progress briefly.",
}

_TOKEN = re.compile(r"\w+", re.UNICODE)
_MIN_TOKEN_LENGTH = 4


def _tokens(text: str) -> set[str]:
    return {token for token in _TOKEN.findall(normalize_text(text)) if len(token) >= _MIN_TOKEN_LENGTH}


def find_focus_topic(topics: list[dict], question: str) -> dict | None:
    """Return the student's topic that the question is about, or None.

    A topic matches when its whole name appears in the question (best), or when they share
    a word of at least four letters. Ties go to the first topic (the list is most urgent first).
    """
    question_text = normalize_text(question)
    question_tokens = _tokens(question)
    best, best_score = None, 0
    for summary in topics:
        name = normalize_text(summary["topic"])
        score = 100 if name and name in question_text else len(_tokens(name) & question_tokens)
        if score > best_score:
            best, best_score = summary, score
    return best


def build_adaptation(summary: dict) -> dict:
    """Teaching adaptation for one topic summary (from ProfileService.topic_summary)."""
    level = summary["mastery_level"]
    style = STYLE_BY_LEVEL.get(level, STANDARD)
    instructions = _STYLE_INSTRUCTIONS[style]
    if level == "insufficient_data":
        instructions = (
            "The student has answered very few questions on this topic, so their level is unknown. "
            + instructions
        )
    note = _STATUS_NOTES.get(summary["status"])
    if note:
        instructions += " " + note
    concepts = [entry["concept"] for entry in summary.get("missed_concepts", [])[:3]]
    if concepts:
        instructions += " The student often misses: " + ", ".join(concepts) + ". Address these explicitly."
    return {
        "personalized": True,
        "focus_topic": summary["topic"],
        "mastery_level": level,
        "mastery_score": summary["mastery_score"],
        "status": summary["status"],
        "style": style,
        "instructions": instructions,
    }


NOT_PERSONALIZED = {"personalized": False}
