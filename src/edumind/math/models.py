"""Data models and the extractor interface for math extraction."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Iterable, Iterator


class PageStatus(str, Enum):
    CLEAN = "clean"  # no math signals found; plain text is trustworthy
    NATIVE_OK = "native_ok"  # math present and fully reconstructed from the PDF text layer
    NEEDS_VISION = "needs_vision"  # at least one expression is uncertain; do not trust native text
    VISION_OK = "vision_ok"  # transcribed by the vision backend
    VISION_FAILED = "vision_failed"  # vision call or parsing failed; nothing was invented


class ItemStatus(str, Enum):
    RELIABLE = "reliable"  # positive evidence that the expression is complete and correctly rebuilt
    UNCERTAIN = "uncertain"  # something may be missing or corrupted; native text kept as read
    REQUIRES_VISION = "requires_vision"  # native extraction cannot rebuild the mathematical structure


class ExtractionError(RuntimeError):
    """Raised for unusable input (unreadable PDF, page out of range)."""


@dataclass(frozen=True)
class MathItem:
    page_number: int
    kind: str  # "formula" | "mixed" | "fragment"
    text: str  # what was read from the page (uncertain parts are marked, never guessed)
    latex: str | None
    source: str  # "native" | "vision"
    status: ItemStatus
    reasons: tuple[str, ...] = ()
    bbox: tuple[float, float, float, float] | None = None
    latex_valid: bool | None = None
    validation_errors: tuple[str, ...] = ()
    raw_text: str | None = None  # text exactly as read, when `text` was normalized (e.g. In -> ln)
    normalizations: tuple[str, ...] = ()  # every normalization applied, for traceability
    evidence: tuple[str, ...] = ()  # positive checks that passed (only meaningful for reliable items)

    def to_dict(self) -> dict:
        return {
            "page_number": self.page_number,
            "kind": self.kind,
            "text": self.text,
            "latex": self.latex,
            "source": self.source,
            "status": self.status.value,
            "reasons": list(self.reasons),
            "bbox": list(self.bbox) if self.bbox else None,
            "latex_valid": self.latex_valid,
            "validation_errors": list(self.validation_errors),
            "raw_text": self.raw_text,
            "normalizations": list(self.normalizations),
            "evidence": list(self.evidence),
        }


@dataclass
class PageExtraction:
    page_number: int
    source_filename: str
    backend: str
    status: PageStatus
    original_text: str  # identical to what the existing PDFLoader produces (for old/new comparison)
    text: str  # reconstruction by this backend (not used for indexing in Phase 2)
    items: list[MathItem] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    vision_regions: list[tuple[float, float, float, float]] = field(default_factory=list)  # local bboxes to re-read

    def to_dict(self) -> dict:
        return {
            "page_number": self.page_number,
            "source_filename": self.source_filename,
            "backend": self.backend,
            "status": self.status.value,
            "original_text": self.original_text,
            "text": self.text,
            "items": [item.to_dict() for item in self.items],
            "reasons": list(self.reasons),
            "usage": dict(self.usage),
            "vision_regions": [list(r) for r in self.vision_regions],
        }


class FormulaExtractor(ABC):
    """Interface implemented by the native and vision backends."""

    name: str = "abstract"

    @abstractmethod
    def extract_pages(self, pdf_path: Path, pages: Iterable[int]) -> Iterator[PageExtraction]:
        """Yield one PageExtraction per requested 1-based page number."""

    def extract_page(self, pdf_path: Path, page_number: int) -> PageExtraction:
        return next(iter(self.extract_pages(pdf_path, [page_number])))
