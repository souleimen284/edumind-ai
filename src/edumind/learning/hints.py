"""Hints for quiz questions: a small one, then a bigger one, that must not give the answer away.

The right answer is known here, so every hint is checked against it. A hint that reveals it is regenerated once;
if that fails too, the student is pointed to the page of the book instead.
"""

import json
import re
from uuid import uuid4

from sqlalchemy import select

from edumind.guardrails.input_guard import is_french
from edumind.rag.jsonutil import loads_lenient, repair_latex

from .models import Quiz, QuizHint, QuizQuestion
from .schemas import option_named

MAX_HINTS = 2
_TRUE_FALSE = re.compile(r"\b(?:vraie?|fausse|faux|true|false|correcte?|incorrecte?)\b", re.I)
_OPTION_LETTER = re.compile(r"\b(?:option|réponse|reponse|choix|answer|choice)\s+\(?[A-H]\b", re.I)


def hint_prompt(question: QuizQuestion, options: list[str], previous: list[str]) -> str:
    size = ("Give ONE bigger hint (at most 4 short sentences) that goes further than the previous one: name the rule or "
            "formula to use and how to start with the data of this question."
            if previous else
            "Give ONE small hint (1 or 2 short sentences): recall the notion to use, or ask a question that helps to start.")
    choices = "Choices: " + " | ".join(options) + "\n" if options else ""
    earlier = "Hint already given (do not repeat it): " + " / ".join(previous) + "\n" if previous else ""
    return f"""You are helping a student during a quiz without giving the answer. Write in the language of the question.
Question: {question.question_text}
{choices}Right answer (secret, for you only): {question.correct_option or question.expected_answer}
Explanation (secret, for you only): {question.explanation}
{earlier}Rules:
- {size}
- NEVER state the right answer or an equivalent of it, never say that a statement is true or false, and never name or rule out a choice.
- Do not carry out the last step of the calculation.
- Write formulas in LaTeX between $...$; inside JSON every backslash is doubled, e.g. "$\\\\sqrt{{x}}$".
Return only JSON: {{"hint": "string"}}
"""


def _plain(text: str) -> str:
    """Lower case, without LaTeX decoration; spaces are kept so that words and numbers stay separate."""
    text = text.lower().replace("\\dfrac", "\\frac").replace("\\tfrac", "\\frac")
    return re.sub(r"\\(?:left|right|displaystyle|quad|text|,|;|!|\(|\)|\[|\])|[{}$*]", "", text).strip(" .")


def _contains(text: str, secret: str) -> bool:
    """Whether the secret stands on its own in the text: "2" is not in "12" or "0,2", "x = 3" is in "donc x=3"."""
    pattern = r"\s*".join(re.escape(character) for character in secret if not character.isspace())
    return re.search(r"(?<!\w)(?<!\d[.,])" + pattern + r"(?!\w)(?![.,]\d)", text) is not None


def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]{5,}", text.lower()))


def gives_away_answer(hint: str, question_text: str, question_type: str, answer: str, options: list[str]) -> bool:
    """True when the hint contains the answer, a choice, or most of the wording of a written answer."""
    if question_type == "true_false":
        return bool(_TRUE_FALSE.search(hint))
    if options and _OPTION_LETTER.search(hint):
        return True
    shown, asked = _plain(hint), _plain(question_text)
    for secret in [answer, *options]:
        part = _plain(secret)
        if part and _contains(shown, part) and not _contains(asked, part):
            return True
    secret_words = _words(answer) - _words(question_text)
    return len(secret_words) >= 3 and len(secret_words & _words(hint)) / len(secret_words) > 0.6


class HintService:
    def __init__(self, session_factory, llm) -> None:
        self.session_factory = session_factory
        self.llm = llm

    def given(self, session, quiz_id: str) -> dict[str, list[str]]:
        """Hints already shown in this quiz, by question, so that reopening the quiz shows them again."""
        rows = session.execute(
            select(QuizHint.quiz_question_id, QuizHint.text)
            .join(QuizQuestion, QuizHint.quiz_question_id == QuizQuestion.id)
            .where(QuizQuestion.quiz_id == quiz_id).order_by(QuizHint.level)
        )
        hints: dict[str, list[str]] = {}
        for question_id, text in rows:
            hints.setdefault(question_id, []).append(text)
        return hints

    def next_hint(self, quiz_id: str, student_id: str, question_id: str) -> dict:
        with self.session_factory() as session:
            quiz = session.get(Quiz, quiz_id)
            question = session.get(QuizQuestion, question_id)
            if quiz is None or quiz.student_id != student_id or question is None or question.quiz_id != quiz_id:
                raise LookupError("Quiz question not found")
            if quiz.status == "completed":
                raise ValueError("This quiz has already been submitted")
            hints = self.given(session, quiz_id).get(question_id, [])
        if len(hints) < MAX_HINTS:
            text = self._write(question, json.loads(question.options_json or "[]"), hints)  # no transaction is open here
            with self.session_factory.begin() as session:
                session.add(QuizHint(id=str(uuid4()), quiz_question_id=question_id, level=len(hints) + 1, text=text))
            hints = [*hints, text]
        return {"question_id": question_id, "hints": hints, "remaining": MAX_HINTS - len(hints)}

    def _write(self, question: QuizQuestion, options: list[str], previous: list[str]) -> str:
        options = options if question.question_type == "mcq" else []
        answer = question.correct_option or question.expected_answer
        answer = option_named(answer, options) or answer
        prompt = hint_prompt(question, options, previous)
        feedback = ""
        for _ in range(2):
            raw = self.llm.generate(prompt + feedback)  # a provider failure is reported to the student, not hidden
            try:
                payload = loads_lenient(raw)
                hint = repair_latex(str(payload.get("hint") or "").strip())
            except Exception:  # noqa: BLE001 - unreadable reply: same treatment as an unusable hint
                hint = ""
            if hint and hint not in previous and not gives_away_answer(
                    hint, question.question_text, question.question_type, answer, options):
                return hint[:800]
            feedback = "\nYour previous hint was unusable: it was empty, repeated or gave the answer away. Write another one."
        if is_french(question.question_text):
            return f"Relis la page {question.source_page} du livre : tu y trouveras la notion à utiliser."
        return f"Read page {question.source_page} of the book again: it explains the notion you need."
