"""Validation of generated math quizzes (Milestone 6, Phase 5).

A generated question is accepted only if it is (a) grounded: cited page and file were among the
retrieved passages; (b) well formed: balanced LaTeX delimiters, distinct non-equivalent options,
a real explanation; and (c) solvable: an independent solving pass, which never sees the
expected answer, reaches the same answer. Only a DEFINITE mismatch rejects a question; answers
that cannot be compared mathematically (plain text) are reported as unverified, never as wrong.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from edumind.retrieval.models import RetrievalResult

from edumind.rag.jsonutil import loads_lenient

from edumind.learning.schemas import option_named
from edumind.learning.topics import normalize_true_false

from .compare import compare_answers

MIN_EXPLANATION_CHARACTERS = 20

QUIZ_RULES = """Math quiz rules:
- Ask about the subject of the course itself (mathematics, physics...), as shown by the passages.
- Every question must be solvable from the course context alone and have ONE exact answer.
- Write all mathematical notation in LaTeX between $...$ (for example $f'(x)=2x$) and keep it consistent with the course. Inside JSON every backslash is doubled ("$\\\\frac{a}{b}$").
- Prefer questions based on definitions, theorems, properties and worked methods. Never base a computation on a passage with a WARNING.
- expected_answer is the final result only (an expression, a number or a short statement). The explanation must show the solution step by step and name the rule or theorem used.
- For multiple choice, options must be distinct and not equivalent to each other; correct_option must be one of them verbatim.
- source_page must be a page shown in the context that supports the question."""


@dataclass
class QuizValidation:
    problems: list[str] = field(default_factory=list)
    verified: int = 0
    unverified: int = 0
    solver_ran: bool = False

    @property
    def ok(self) -> bool:
        return not self.problems

    def summary(self) -> dict:
        return {"checked_by_solver": self.solver_ran, "verified_questions": self.verified,
                "unverified_questions": self.unverified}


def _balanced_math(text: str) -> bool:
    if text.count("$") % 2:
        return False
    for segment in re.findall(r"\$(.+?)\$", text, re.S):
        if segment.count("{") != segment.count("}") or segment.count("(") != segment.count(")"):
            return False
    return True


def structural_problems(questions, results: list[RetrievalResult]) -> list[str]:
    pages = {(result.source_filename, result.page_number) for result in results}
    page_numbers = {page for _, page in pages}
    problems: list[str] = []
    for number, q in enumerate(questions, start=1):
        label = f"Q{number}"
        if q.source_page not in page_numbers or (q.source_filename, q.source_page) not in pages:
            problems.append(f"{label}: source page {q.source_page} ({q.source_filename}) was not in the retrieved context")
        texts = [q.question_text, q.explanation, q.expected_answer, *q.options]
        if not all(_balanced_math(text) for text in texts):
            problems.append(f"{label}: unbalanced LaTeX delimiters or brackets")
        if len(q.explanation.strip()) < MIN_EXPLANATION_CHARACTERS or q.explanation.strip() == q.expected_answer.strip():
            problems.append(f"{label}: the explanation is missing or just repeats the answer")
        if q.question_type == "mcq":
            for i, a in enumerate(q.options):
                for b in q.options[i + 1:]:
                    if a.strip().lower() == b.strip().lower() or compare_answers(a, b).equivalent:
                        problems.append(f"{label}: options {a!r} and {b!r} are the same answer")
    return problems


def solver_prompt(questions) -> str:
    items = []
    for number, q in enumerate(questions, start=1):
        entry = {"index": number, "question": q.question_text, "type": q.question_type}
        if q.options:
            entry["options"] = q.options
        items.append(entry)
    return (
        "Solve each of the following school questions independently. Work it out; do not guess.\n"
        "For a multiple-choice question answer with the exact text of the chosen option; for true_false "
        "answer true or false; otherwise give only the final answer.\n"
        'Return only JSON: {"answers": [{"index": 1, "answer": "string"}]}\n'
        f"Questions:\n{json.dumps(items, ensure_ascii=False)}"
    )


def _expected(q) -> str:
    return q.correct_option if q.question_type == "mcq" and q.correct_option else q.expected_answer


def _same(q, solved: str) -> bool | None:
    """True/False when the comparison is decisive, None when it cannot be decided."""
    expected = _expected(q)
    if q.question_type == "true_false":
        answer = normalize_true_false(solved)
        return None if answer is None else answer == normalize_true_false(expected)
    if q.question_type == "mcq":  # a solver that answers "B" means the second option, not a variable called B
        solved = option_named(solved, q.options) or solved
    if solved.strip().lower() == expected.strip().lower():
        return True
    verdict = compare_answers(expected, solved)
    if verdict.equivalent:
        return True
    if verdict.verdict == "different":
        return False
    # plain text vs plain text: for MCQ a different option text is a definite mismatch
    if q.question_type == "mcq" and any(solved.strip().lower() == o.strip().lower() for o in q.options):
        return False
    return None


def parse_solver_answers(raw: str) -> dict[int, str]:
    payload = loads_lenient(raw)
    return {int(item["index"]): str(item["answer"]) for item in payload["answers"]}


def validate_math_quiz(questions, results: list[RetrievalResult], llm) -> QuizValidation:
    validation = QuizValidation(problems=structural_problems(questions, results))
    try:
        solved = parse_solver_answers(llm.generate(solver_prompt(questions)))
        validation.solver_ran = True
    except Exception:  # noqa: BLE001 - an unavailable solver means "unverified", not "invalid"
        validation.unverified = len(questions)
        return validation
    for number, q in enumerate(questions, start=1):
        if number not in solved:
            validation.unverified += 1
            continue
        verdict = _same(q, solved[number])
        if verdict is True:
            validation.verified += 1
        elif verdict is False:
            validation.problems.append(
                f"Q{number}: an independent solution gives {solved[number]!r}, not the expected answer; "
                "the question may be wrong or ambiguous"
            )
        else:
            validation.unverified += 1
    return validation
