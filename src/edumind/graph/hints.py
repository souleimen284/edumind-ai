"""Hint mode: help in three steps (small hint, bigger hint, full solution) instead of a direct answer.

The model is asked for the final answer in a separate field that never leaves the server. Code uses it to check
that a hint does not already give the result away; a hint that does is regenerated once, then withheld.
"""

import re

from edumind.guardrails.prompting import wrap_history, wrap_untrusted_context
from edumind.rag.jsonutil import loads_lenient

SMALL_HINT, BIGGER_HINT, FULL_SOLUTION = 1, 2, 3

_LEVEL_RULES = {
    SMALL_HINT: (
        "Give ONE small hint (at most 3 short sentences): point to the definition, theorem or method to use and ask a "
        "question that helps the student start. Do not carry out any step of the solution."
    ),
    BIGGER_HINT: (
        "Give ONE bigger hint (at most 6 short sentences) that goes further than the previous ones: show how to set up "
        "the first step for this exercise and say what to do next. Stop before the last steps."
    ),
}


def hint_prompt(level: int, question: str, context: str, previous: list[str], adaptation: str | None = None) -> str:
    student_block = f"Student profile and teaching adaptation:\n{adaptation}\n" if adaptation else ""
    earlier = f"Hints already given (do not repeat them):\n{wrap_history(chr(10).join(previous))}\n" if previous else ""
    return f"""You are a careful tutor helping a student solve an exercise by themselves. Answer in the language of the exercise.
Exercise or question: {question}
Course context (each passage is labelled with its source and page):
{wrap_untrusted_context(context or "[No relevant course context.]")}
{student_block}{earlier}Rules:
- {_LEVEL_RULES[level]}
- NEVER state the final result in the hint, not even as an example or a check.
- Use only the course context for definitions, theorems and formulas, and cite the page, e.g. "(p. 12)".
- A passage with a WARNING has unreliable formulas: do not rely on them.
- Write formulas in LaTeX between $...$.
- If the course context does not cover the exercise, or it is not about this course, set insufficient_context to true and say so.
Return only JSON with this shape:
{{"answer": "the hint only", "insufficient_context": true or false, "cited_pages": [page numbers you relied on], "final_answer": "the final result of the exercise, never shown to the student"}}
"""


def solution_note(previous: list[str]) -> str:
    """Added to the normal tutor prompt when the student asks for the full solution after hints."""
    return ("\nThe student tried this exercise with the hints below and now asks for the full solution. Follow the same "
            "method, show every step and end with the final result.\n" + wrap_history("\n".join(previous)) + "\n")


def _squash(text: str) -> str:
    text = text.lower().replace("\\dfrac", "\\frac").replace("\\tfrac", "\\frac")
    return re.sub(r"\\(?:left|right|displaystyle|quad|text|,|;|!|\(|\)|\[|\])|[\s{}$*]", "", text).rstrip(".")


def gives_away_answer(raw: str, hint: str, question: str) -> bool:
    """True when the hint contains the model's own final answer (or one of its parts).

    Parts shorter than three characters, or already written in the exercise, prove nothing and are ignored.
    """
    try:
        final = loads_lenient(raw).get("final_answer")
    except Exception:  # an unreadable reply is handled by the output guard, not here
        return False
    if not isinstance(final, (str, int, float)):
        return False
    shown, asked = _squash(hint), _squash(question)
    for part in [str(final), *re.split(r";|,\s|\s(?:ou|or|et|and)\s", str(final))]:
        part = _squash(part)
        if len(part) >= 3 and part not in asked and re.search(re.escape(part) + r"(?![\w])", shown):
            return True
    return False


WITHHELD = (
    "I could not write a hint without giving the answer away. Ask for a bigger hint, or show the full solution.",
    "Je n'ai pas réussi à écrire un indice sans donner la réponse. Demandez un indice plus précis ou la solution complète.",
)
