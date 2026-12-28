"""Deterministic citation validation against the pages that were actually retrieved."""

import re

from pydantic import BaseModel, Field

from .monitor import monitor
from .schemas import GuardResult

_PAGE_LIST = re.compile(r"\b(?:pp?\.|pages?)\s*((?:\d{1,4})(?:\s*(?:,|;|-|–|et|and|&)\s*\d{1,4})*)", re.I)


class CitationReport(GuardResult):
    guard: str = "citation"
    valid_pages: list[int] = Field(default_factory=list)
    invalid_pages: list[int] = Field(default_factory=list)
    mentioned_pages: list[int] = Field(default_factory=list)
    missing: bool = False

    def feedback(self, allowed: list[int]) -> str:
        parts = []
        if self.invalid_pages:
            parts.append("These cited pages were not among the retrieved pages: "
                         + ", ".join(map(str, self.invalid_pages)) + ". Remove them.")
        if self.missing:
            parts.append("The answer cites no course page. If it uses a result of the course, cite its page; if it rests on general "
                         "knowledge, keep it, cite nothing and say in one sentence that this rule was not found in the course pages consulted.")
        parts.append("Cite only these pages: " + ", ".join(map(str, allowed))
                     + ' (for example "(p. N)") and put the used pages in cited_pages. Do not invent pages.')
        return " ".join(parts)


def pages_mentioned(answer: str) -> list[int]:
    found: list[int] = []
    for match in _PAGE_LIST.finditer(answer or ""):
        found.extend(int(n) for n in re.findall(r"\d{1,4}", match.group(1)))
    return sorted(set(found))


def validate_citations(answer: str, cited_pages: list[int], retrieved_pages: set[int],
                       insufficient: bool = False) -> CitationReport:
    """Compare cited and mentioned pages with the retrieval result (never with other LLM text)."""
    with monitor.timed() as timer:
        mentioned = pages_mentioned(answer)
        claimed = sorted(set(cited_pages) | set(mentioned))
        invalid = [page for page in claimed if page not in retrieved_pages]
        valid = [page for page in claimed if page in retrieved_pages]
        missing = bool(retrieved_pages) and not insufficient and not claimed
        report = CitationReport(valid_pages=valid, invalid_pages=invalid, mentioned_pages=mentioned, missing=missing)
        if invalid or missing:
            report.action, report.category = "retry", "invalid_citation"
            report.reasons = (["invented_page"] if invalid else []) + (["missing_citation"] if missing else [])
    monitor.record("citation", report.action, report.category, "output", timer["ms"])
    return report
