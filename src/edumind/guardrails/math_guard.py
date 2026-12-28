"""Mathematical guardrails. They reuse the existing math engine; nothing here executes student input.

* answer checks: cited pages, formulas absent from the retrieved text, unreliable pages (math.tutoring)
* LaTeX structure: unbalanced delimiters or malformed commands (math.latex_validator)
* equivalence: three-valued, so "unsupported expression" is never reported as "wrong" (math.compare)
"""

from pydantic import BaseModel, Field

from edumind.math.compare import compare_answers
from edumind.math.latex_validator import validate_latex
from edumind.math.tutoring import MathChecks, check_math_answer, extract_formulas, format_check_notes
from edumind.retrieval.models import RetrievalResult

from .monitor import monitor
from .schemas import GuardResult


class MathReport(GuardResult):
    guard: str = "math"
    checks: MathChecks | None = None
    malformed_formulas: list[str] = Field(default_factory=list)

    model_config = {"arbitrary_types_allowed": True}


class MathEquivalence(BaseModel):
    status: str   # equivalent | different | unsupported
    detail: str = ""
    near_miss: bool = False  # different, but within rounding distance


def malformed_formulas(answer: str) -> list[str]:
    bad = []
    for formula in extract_formulas(answer):
        if not validate_latex(formula).valid:
            bad.append(formula[:60])
    return bad


def check_answer(answer: str, cited_pages: list[int], results: list[RetrievalResult], question: str = "",
                 insufficient_context: bool = False, is_hint: bool = False) -> MathReport:
    with monitor.timed() as timer:
        checks = check_math_answer(answer, cited_pages, results, question, insufficient_context)
        if is_hint:  # a hint naturally names expressions of the exercise that the book does not contain
            checks.formulas_not_in_context = []
        malformed = malformed_formulas(answer)
        report = MathReport(checks=checks, malformed_formulas=malformed)
        if not checks.clean or malformed:
            report.action, report.category = "warn", "unverified_math"
            report.reasons = [name for name, flag in (
                ("unsupported_citation", checks.unsupported_citations), ("formula_not_in_context", checks.formulas_not_in_context),
                ("unreliable_page", checks.unreliable_pages), ("malformed_latex", malformed)) if flag]
    monitor.record("math", report.action, report.category, "output", timer["ms"])
    return report


def notes(report: MathReport) -> str:
    """The existing frontend-compatible "Note:" lines, plus a malformed-notation note."""
    text = format_check_notes(report.checks) if report.checks else ""
    if report.malformed_formulas:
        text += ("\n" if text else "\n\n") + "Note: some formulas in this answer may be malformed; please check the notation."
    return text


def equivalence(expected: str, submitted: str) -> MathEquivalence:
    verdict = compare_answers(expected, submitted)
    status = {"equivalent": "equivalent", "different": "different"}.get(verdict.verdict, "unsupported")
    return MathEquivalence(status=status, detail=verdict.detail, near_miss=verdict.numerically_close)
