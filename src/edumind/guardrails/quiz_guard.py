"""Quiz guardrails: structure, answer consistency, sources and (for math courses) solver verification.

Reuses the existing math checks (structural_problems, validate_math_quiz); adds the checks that apply to every
course. Correct answers are never exposed here: the report contains question numbers and problem codes only.
"""

import re

from pydantic import Field

from edumind.math.quiz import QuizValidation, structural_problems, validate_math_quiz
from edumind.retrieval.models import RetrievalResult

from .monitor import monitor
from .schemas import GuardResult

_CORRECT_STATEMENT = re.compile(
    r"(?:la\s+(?:bonne\s+)?r[ée]ponse\s+(?:correcte\s+)?est|the\s+correct\s+answer\s+is|correct\s+answer\s*:)\s*[\"“«']?([^.,;\n\"”»']{1,60})",
    re.I)
_TRUTH = re.compile(r"\b(?:cette\s+(?:affirmation|proposition)|l['’]affirmation|the\s+statement|this\s+statement)\s+est\s+"
                    r"(vraie|fausse)|\b(?:the\s+statement|this\s+statement)\s+is\s+(true|false)\b", re.I)
_MIN_TEXT = 2  # catches blank or one-character questions; realistic ones are far longer
_MIN_EXPLANATION = 15


class QuizReport(GuardResult):
    guard: str = "quiz"
    problems: list[str] = Field(default_factory=list)
    verified: int = 0
    unverified: int = 0
    solver_ran: bool = False

    @property
    def ok(self) -> bool:
        return not self.problems

    def summary(self) -> dict:
        return {"checked_by_solver": self.solver_ran, "verified_questions": self.verified,
                "unverified_questions": self.unverified}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _question_problems(number: int, q, allowed_types: list[str] | None) -> list[str]:
    label, problems = f"Q{number}", []
    if allowed_types and q.question_type not in allowed_types:
        problems.append(f"{label}: question type {q.question_type!r} was not requested")
    if len(re.sub(r"\s", "", q.question_text)) < _MIN_TEXT:
        problems.append(f"{label}: the question text is too short to be a question")
    if len(q.explanation.strip()) < _MIN_EXPLANATION:
        problems.append(f"{label}: the explanation is missing or too short")
    if q.question_type == "mcq":
        options = [_norm(o) for o in q.options]
        if len(set(options)) != len(options):
            problems.append(f"{label}: duplicate options")
        if options.count(_norm(q.correct_option or "")) != 1:
            problems.append(f"{label}: the correct option must appear exactly once among the options")
        expected = _norm(q.expected_answer)
        letter = expected[:1] if len(expected) == 1 else ""
        by_letter = options[ord(letter) - 97] if letter and "a" <= letter <= "z" and ord(letter) - 97 < len(options) else None
        if expected != _norm(q.correct_option or "") and by_letter != _norm(q.correct_option or ""):
            problems.append(f"{label}: expected_answer does not match the correct option")
        for statement in _CORRECT_STATEMENT.findall(q.explanation):
            named = _norm(statement)
            if named in options and named != _norm(q.correct_option or ""):
                problems.append(f"{label}: the explanation names a different correct answer than the one recorded")
                break
    elif q.question_type == "true_false":
        claimed = _TRUTH.search(q.explanation)
        if claimed:
            says_true = (claimed.group(1) or claimed.group(2)).lower() in ("vraie", "true")
            if says_true != (q.expected_answer.strip().lower() == "true"):
                problems.append(f"{label}: the explanation contradicts the recorded true/false answer")
    return problems


def validate_quiz(questions, results: list[RetrievalResult], *, math_mode: bool, llm=None,
                  requested_types: list[str] | None = None, requested_count: int | None = None) -> QuizReport:
    with monitor.timed() as timer:
        problems: list[str] = []
        if requested_count is not None and len(questions) != requested_count:
            problems.append(f"the quiz has {len(questions)} questions instead of {requested_count}")
        for number, q in enumerate(questions, start=1):
            problems.extend(_question_problems(number, q, requested_types))
        texts = [_norm(q.question_text) for q in questions]
        if len(set(texts)) != len(texts):
            problems.append("duplicate questions")
        report = QuizReport()
        if math_mode:
            math: QuizValidation = validate_math_quiz(questions, results, llm)  # structure + independent solver
            problems.extend(math.problems)
            report.verified, report.unverified, report.solver_ran = math.verified, math.unverified, math.solver_ran
        else:
            problems.extend(structural_problems(questions, results))
        report.problems = list(dict.fromkeys(problems))
        if report.problems:
            report.action, report.category, report.reasons = "retry", "quiz_invalid", [p.split(":")[0] for p in report.problems[:5]]
    monitor.record("quiz", report.action, report.category, "quiz", timer["ms"])
    return report
