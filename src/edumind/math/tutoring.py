"""Math-aware tutoring helpers (Milestone 6, Phase 5).

Everything here is additive and only activates when the retrieved chunks come from the math
chunking profile (metadata `chunk_profile == "math"`). Other courses keep the original prompts.

Three jobs:
  * build a context that tells the model WHAT each retrieved passage is (definition, theorem,
    method, activity ...) and how trustworthy its formulas are;
  * a prompt that requires step-by-step explanations grounded in that context, with page
    citations and an honest refusal when the evidence does not contain the needed result;
  * deterministic checks on the model's answer (citations must be retrieved pages; formulas
    written in the answer that do not appear in the course text are reported, not hidden).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from edumind.guardrails.prompting import wrap_untrusted_context
from edumind.retrieval.models import RetrievalResult

KIND_LABELS = {
    "definition": "Définition",
    "theorem": "Théorème",
    "property": "Propriété",
    "corollary": "Corollaire",
    "method": "Méthode",
    "notation": "Notation",
    "activity": "Activité (exploration, not a stated result)",
    "example": "Exemple résolu",
    "exercise": "Exercice (statement only, no solution unless shown)",
    "text": "Course text",
    "heading": "Section title",
}
_UNRELIABLE = {"uncertain": "formulas on this passage are uncertain (extracted without verification)",
               "requires_vision": "formulas on this passage could not be extracted reliably"}


def is_math_results(results: list[RetrievalResult]) -> bool:
    return any(result.metadata.get("chunk_profile") == "math" for result in results)


def kind_label(result: RetrievalResult) -> str:
    kind = str(result.metadata.get("block_type", "text"))
    return KIND_LABELS.get(kind, kind.capitalize())


def evidence_warning(result: RetrievalResult) -> str:
    return _UNRELIABLE.get(str(result.metadata.get("chunk_status", "reliable")), "")


def build_math_context(results: list[RetrievalResult], max_characters: int = 12000) -> str:
    if max_characters <= 0:
        raise ValueError("max_characters must be positive")
    sections: list[str] = []
    length = 0
    for result in results:
        chapter = result.metadata.get("chapter_title") or ""
        label = result.metadata.get("block_label") or ""
        header = f"[Source: {result.source_filename}, page {result.page_number} | type: {kind_label(result)}"
        if label:
            header += f" | {label}"
        if chapter:
            header += f" | chapter: {chapter}"
        warning = evidence_warning(result)
        if warning:
            header += f" | WARNING: {warning}"
        section = f"{header}]\n{result.text}"
        if length + len(section) > max_characters:
            break
        sections.append(section)
        length += len(section) + 2
    return "\n\n".join(sections)


def math_tutor_prompt(intent: str, question: str, context: str, adaptation: str | None = None) -> str:
    student_block = (
        f"Student profile and teaching adaptation:\n{adaptation}\n"
        "Adapt depth, tone and examples to this student, but never change a mathematical statement "
        "that the course context supports.\n" if adaptation else ""
    )
    return f"""You are a careful mathematics tutor for a French Bac technique course. Answer in the language of the question.
Intent: {intent}
Question: {question}
Course context (each passage is labelled with its page and its type):
{wrap_untrusted_context(context or "[No relevant course context.]")}
{student_block}Rules:
- Use ONLY the course context for definitions, theorems and formulas. Never invent a formula, a property or a page number.
- Keep mathematical notation exactly as in the context; write your own formulas in LaTeX between $...$.
- Say which kind of result you rely on (definition, theorem/property, formula, method, or an activity/example) and cite its page, e.g. "(p. 148)".
- Explain step by step: state the formula, name every variable and its domain, state the assumptions (for example "f continuous on [a,b]"), then apply it.
- A passage typed "Activité" or "Exercice" is not a stated result; do not present it as a theorem.
- A passage with a WARNING has unreliable formulas: do not rely on its formulas, and tell the student to check the page.
- If the question is not about this course, do not answer it from general knowledge: set insufficient_context to true and say so.
- If the context does not contain the needed formula or statement, set insufficient_context to true and say exactly what is missing instead of guessing.
Return only JSON with this shape:
{{"answer": "clear step-by-step answer with page citations", "insufficient_context": true or false, "cited_pages": [page numbers you relied on]}}
"""


@dataclass
class MathChecks:
    unsupported_citations: list[int] = field(default_factory=list)
    formulas_not_in_context: list[str] = field(default_factory=list)
    unreliable_pages: list[int] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not (self.unsupported_citations or self.formulas_not_in_context or self.unreliable_pages)


_FORMULA = re.compile(r"\$\$(.+?)\$\$|\$(.+?)\$|\\\((.+?)\\\)|\\\[(.+?)\\\]", re.S)
_MIN_FORMULA_CHARACTERS = 5


def _squash(text: str) -> str:
    text = text.replace("\\dfrac", "\\frac").replace("\\tfrac", "\\frac")
    text = re.sub(r"\\(?:left|right|displaystyle|,|;|!)", "", text)
    return re.sub(r"[\s{}]", "", text)


def extract_formulas(answer: str) -> list[str]:
    found = []
    for match in _FORMULA.finditer(answer):
        formula = next(group for group in match.groups() if group is not None).strip()
        if len(_squash(formula)) >= _MIN_FORMULA_CHARACTERS:
            found.append(formula)
    return found


def check_math_answer(
    answer: str, cited_pages: list[int], results: list[RetrievalResult], question: str = "",
    insufficient_context: bool = False,
) -> MathChecks:
    retrieved = {result.page_number for result in results}
    checks = MathChecks()
    checks.unsupported_citations = sorted({page for page in cited_pages if page not in retrieved})
    # pages cited in the text itself, e.g. "(p. 148)" or "page 148"
    for match in re.finditer(r"\b(?:p\.|pp\.|page)\s*(\d{1,4})", answer, re.I):
        page = int(match.group(1))
        if page not in retrieved and page not in checks.unsupported_citations:
            checks.unsupported_citations.append(page)
    checks.unsupported_citations.sort()
    haystack = _squash(" ".join(result.text for result in results) + " " + question)
    checks.formulas_not_in_context = [
        formula for formula in extract_formulas(answer) if _squash(formula) not in haystack
    ]
    # A reply that only says "the course does not cover this" relies on no page, so it gets no page warning.
    relied = set(cited_pages) or (set() if insufficient_context else retrieved)
    checks.unreliable_pages = sorted({
        result.page_number for result in results
        if result.page_number in relied and evidence_warning(result)
    })
    return checks


def format_check_notes(checks: MathChecks) -> str:
    """Short, honest note appended to an answer. Empty when every check passed."""
    notes = []
    if checks.unsupported_citations:
        pages = ", ".join(str(page) for page in checks.unsupported_citations)
        notes.append(f"Note: page(s) {pages} cited above were not among the retrieved course pages; do not rely on them.")
    if checks.unreliable_pages:
        pages = ", ".join(str(page) for page in checks.unreliable_pages)
        notes.append(f"Note: formulas on page(s) {pages} were not extracted reliably; please check them against the book.")
    if checks.formulas_not_in_context:
        shown = "; ".join(f"${formula}$" for formula in checks.formulas_not_in_context[:3])
        notes.append(f"Note: these formulas do not appear in the retrieved course text (they may be intermediate steps): {shown}")
    return "\n\n" + "\n".join(notes) if notes else ""
