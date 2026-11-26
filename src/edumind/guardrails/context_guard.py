"""Context guardrails, applied right after retrieval (the retrieval algorithm itself is untouched).

Checks provenance, usable content and AI-directed instructions hidden in passages, and reports math
reliability. There is deliberately NO similarity threshold: hybrid scores are Reciprocal Rank Fusion values
(about 1/(60+rank)), which measure rank, not relevance, and the project's dev diagnostics show correct pages
at ranks 1-10 with no score that separates them. Sufficiency is therefore decided only by what can be
verified: nothing retrieved, nothing usable, or the model's own insufficient-context flag.
"""

from typing import Any

from pydantic import BaseModel, Field

from .injection_detector import assess
from .monitor import monitor
from .schemas import GuardResult


class PassageIssue(BaseModel):
    index: int
    reason: str  # missing_provenance | no_page | empty_text | embedded_instructions


class ContextReport(GuardResult):
    guard: str = "context"
    usable: list[int] = Field(default_factory=list)          # indexes into the input list
    issues: list[PassageIssue] = Field(default_factory=list)
    unreliable_pages: list[int] = Field(default_factory=list)  # math chunks flagged by extraction


def _metadata(doc: Any) -> dict:
    return doc.get("metadata", {}) if isinstance(doc, dict) else getattr(doc, "metadata", {}) or {}


def _text(doc: Any) -> str:
    return doc.get("text", "") if isinstance(doc, dict) else getattr(doc, "text", "")


class ContextGuard:
    def check(self, documents: list[Any]) -> ContextReport:
        with monitor.timed() as timer:
            report = self._check(documents)
        monitor.record("context", report.action, report.category, "retrieval", timer["ms"])
        return report

    def _check(self, documents: list[Any]) -> ContextReport:
        if not documents:
            return ContextReport(action="reject", category="insufficient_context", reasons=["nothing_retrieved"])
        report = ContextReport()
        for index, doc in enumerate(documents):
            meta, text = _metadata(doc), _text(doc)
            filename, page = meta.get("source_filename"), meta.get("page_number")
            if not isinstance(filename, str) or not filename.strip():
                report.issues.append(PassageIssue(index=index, reason="missing_provenance"))
            elif not isinstance(page, int) or isinstance(page, bool) or page <= 0:
                report.issues.append(PassageIssue(index=index, reason="no_page"))
            elif not isinstance(text, str) or not any(ch.isalnum() for ch in text):
                report.issues.append(PassageIssue(index=index, reason="empty_text"))
            elif assess(text, context_mode=True).suspicious:
                report.issues.append(PassageIssue(index=index, reason="embedded_instructions"))
            else:
                report.usable.append(index)
                if meta.get("chunk_profile") == "math" and meta.get("chunk_status", "reliable") != "reliable":
                    report.unreliable_pages.append(int(page))
        report.unreliable_pages = sorted(set(report.unreliable_pages))
        report.reasons = sorted({issue.reason for issue in report.issues})
        if not report.usable:
            report.action, report.category = "reject", "invalid_retrieval"
        elif report.issues or report.unreliable_pages:
            report.action = "warn"
            report.category = "invalid_retrieval" if report.issues else "unverified_math"
        return report
