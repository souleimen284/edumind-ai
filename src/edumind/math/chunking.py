"""Phase 4: math chunking profile (``CHUNKING_PROFILE=math``).

Turns Phase 3 blocks into LangChain documents sized for the embedder: every chunk is measured with the
real tokenizer (word pieces including special tokens) and never exceeds ``max_pieces`` (256 for
all-MiniLM-L6-v2). The default chunker is not touched; this profile is opt-in.

Rules:
- A block is the unit of meaning. Chunks never cross a block boundary.
- A line is atomic: formula lines are never cut. A single line that cannot fit alone is split at word
  boundaries and the chunk is flagged ``split_unit`` (reported, expected to be rare).
- Every chunk starts with a short header (chapter, section, heading, block label, page), counted in the budget,
  so a chunk is understandable and retrievable on its own.
- Reliable formula lines also get a plain-language rendering so words like "intégrale" or "puissance" match.
  Lines of uncertain or Vision-only formulas are kept as read and are never "repaired".
- The status of a chunk is the weakest status of the formula items that sit on its lines.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from langchain_core.documents import Document

from .structure import Line, MathBlock
from .textutils import plain_language

PieceCounter = Callable[[str], int]
MAX_PIECES = 256
TARGET_WORDS = 150
MAX_HEADER_SHARE = 0.25  # the header may use at most a quarter of the budget

_STRUCTURAL_ONLY = re.compile(r"^[\s⎡⎣⎤⎦⎧⎨⎩⎪⎛⎞⎜⎟⎝⎠⎢⎥]+$")
_SEVERITY = {"reliable": 0, "uncertain": 1, "requires_vision": 2}
_SECTION_FR = {
    "cours": "Cours",
    "resume_du_cours": "Résumé du cours",
    "activites_preliminaires": "Activités préliminaires",
    "exercices": "Exercices et problèmes",
    "apercu_historique": "Aperçu historique",
    "avec_ordinateur": "Avec l'ordinateur",
    "chapter_opening": "Ouverture du chapitre",
}


def load_piece_counter(model_name: str) -> PieceCounter:
    """Word-piece counter of the embedder's own tokenizer (special tokens included, no truncation)."""
    try:
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(model_name)
    except Exception as error:  # offline, missing cache, missing library
        raise RuntimeError(
            f"Cannot load the tokenizer of '{model_name}' ({type(error).__name__}). The math profile must count "
            "real word pieces and has no approximate fallback; run once with network access."
        ) from error

    def count(text: str) -> int:
        return len(tokenizer(text, add_special_tokens=True, truncation=False, verbose=False)["input_ids"])

    return count


@dataclass
class _Unit:
    text: str
    page: int
    statuses: list[str] = field(default_factory=list)  # statuses of the items on this line
    split: bool = False
    plain: str | None = None  # the line without its plain-language rendering, used when the rendering does not fit

    @property
    def words(self) -> int:
        return len(self.text.split())


class MathChunker:
    def __init__(self, count: PieceCounter, max_pieces: int = MAX_PIECES, target_words: int = TARGET_WORDS) -> None:
        if max_pieces < 32:
            raise ValueError("max_pieces must be at least 32")
        if target_words <= 0:
            raise ValueError("target_words must be positive")
        self.count = count
        self.max_pieces = max_pieces
        self.target_words = target_words

    # ----------------------------------------------------------------- header
    def _header_candidates(self, block: MathBlock, heading: str | None) -> list[str]:
        section = _SECTION_FR.get(block.section or "", block.section or "")
        label = block.label
        if block.block_type == "exercise" and label.isdigit():
            label = f"Exercice {label}"
        elif block.block_type == "activity" and label.isdigit():
            label = f"Activité {label}"
        pages = f"p. {block.pages[0]}" if len(block.pages) == 1 else f"p. {block.pages[0]}-{block.pages[-1]}"
        full = [block.chapter_title, section, heading if heading != block.label else None, label]
        medium = [block.chapter_title, section, label]
        short = [label, None]
        out = []
        for parts in (full, medium, short):
            text = " — ".join(p for p in parts if p)
            out.append(f"{text} ({pages})" if text else f"({pages})")
        out.append(f"({pages})")
        return out

    def _choose_header(self, block: MathBlock, heading: str | None) -> str:
        budget = int(self.max_pieces * MAX_HEADER_SHARE)
        for candidate in self._header_candidates(block, heading):
            if self.count(candidate) <= budget:
                return candidate
        return self._header_candidates(block, heading)[-1]

    # ----------------------------------------------------------------- units
    def _units(self, block: MathBlock) -> list[_Unit]:
        per_line: dict[int, list[str]] = {}
        for item, line in zip(block.items, block.item_lines):
            per_line.setdefault(id(line), []).append(item["status"])
        units: list[_Unit] = []
        for index, line in enumerate(block.line_entries):
            text = line.text.strip()
            if not text or _STRUCTURAL_ONLY.match(text):
                continue
            if index == 0 and block.block_type != "text" and text == block.label:
                continue  # the marker line is carried by the header
            statuses = per_line.get(id(line), [])
            plain = None
            if statuses and all(s == "reliable" for s in statuses):
                spoken = plain_language(text)
                if spoken and spoken != text:
                    plain, text = text, f"{text} [{spoken}]"
            units.append(_Unit(text, line.page, list(statuses), plain=plain))
        return units

    def _render(self, header: str, units: list[_Unit]) -> str:
        return header + "\n" + " ".join(u.text for u in units)

    def _split_unit(self, header: str, unit: _Unit) -> list[_Unit]:
        """Split a line that does not fit on its own at word boundaries (last resort, flagged)."""
        parts: list[_Unit] = []
        current: list[str] = []
        for word in unit.text.split():
            pieces = [word]
            while pieces:
                candidate = " ".join(current + [pieces[0]])
                if self.count(self._render(header, [_Unit(candidate, unit.page)])) <= self.max_pieces:
                    current.append(pieces.pop(0))
                    continue
                if current:
                    parts.append(_Unit(" ".join(current), unit.page, list(unit.statuses), True))
                    current = []
                    continue
                # a single word longer than the budget: cut it by characters
                head = pieces[0]
                cut = len(head)
                while cut > 1 and self.count(self._render(header, [_Unit(head[:cut], unit.page)])) > self.max_pieces:
                    cut = max(1, cut // 2)
                parts.append(_Unit(head[:cut], unit.page, list(unit.statuses), True))
                pieces[0] = head[cut:]
                if not pieces[0]:
                    pieces.pop(0)
        if current:
            parts.append(_Unit(" ".join(current), unit.page, list(unit.statuses), True))
        return parts

    # ----------------------------------------------------------------- packing
    def chunk_block(self, block: MathBlock, heading: str | None = None) -> list[tuple[str, list[_Unit]]]:
        header = self._choose_header(block, heading)
        groups: list[list[_Unit]] = []
        current: list[_Unit] = []
        words = 0
        for unit in self._units(block):
            pieces = [unit]
            if self.count(self._render(header, [unit])) > self.max_pieces and unit.plain is not None:
                # the spoken rendering is optional: drop it before ever splitting a formula line
                unit = _Unit(unit.plain, unit.page, unit.statuses)
                pieces = [unit]
            if self.count(self._render(header, [unit])) > self.max_pieces:
                pieces = self._split_unit(header, unit)
            for part in pieces:
                if current and (
                    words >= self.target_words or self.count(self._render(header, current + [part])) > self.max_pieces
                ):
                    groups.append(current)
                    current, words = [], 0
                current.append(part)
                words += part.words
        if current:
            groups.append(current)
        return [(header, group) for group in groups]

    def chunk_blocks(self, blocks: Iterable[MathBlock], course_id: str, source_filename: str, source_path: str = "") -> list[Document]:
        if not course_id.strip():
            raise ValueError("course_id must not be empty")
        documents: list[Document] = []
        per_page: dict[int, int] = {}
        heading: str | None = None
        heading_chapter: tuple | None = None
        for block in blocks:
            chapter = (block.chapter_number, block.chapter_title)
            if chapter != heading_chapter:
                heading, heading_chapter = None, chapter
            if block.block_type == "heading":
                heading = block.label
            for header, group in self.chunk_block(block, heading if block.block_type != "heading" else None):
                text = self._render(header, group)
                pieces = self.count(text)
                if pieces > self.max_pieces:  # cannot happen by construction; fail loudly rather than truncate silently
                    raise RuntimeError(f"chunk of block {block.block_id} has {pieces} word pieces (> {self.max_pieces})")
                statuses = [s for u in group for s in u.statuses]
                weakest = max(statuses, key=lambda s: _SEVERITY[s]) if statuses else "no_math"
                if weakest == "reliable" and block.status != "reliable" and "vision_unvalidated" in block.reasons:
                    weakest = "uncertain"
                page = group[0].page
                index = per_page.get(page, 0)
                per_page[page] = index + 1
                counts = Counter(statuses)
                documents.append(
                    Document(
                        page_content=text,
                        metadata={
                            "course_id": course_id,
                            "source_filename": source_filename,
                            "source_path": source_path,
                            "page_number": page,
                            "chunk_index": index,
                            "chunk_profile": "math",
                            "block_id": block.block_id,
                            "block_type": block.block_type,
                            "block_label": block.label,
                            "chapter_number": block.chapter_number if block.chapter_number is not None else -1,
                            "chapter_title": block.chapter_title or "",
                            "section": block.section or "",
                            "pages": ",".join(str(p) for p in block.pages),
                            "block_status": block.status,
                            "chunk_status": weakest,
                            "n_reliable": counts.get("reliable", 0),
                            "n_uncertain": counts.get("uncertain", 0),
                            "n_requires_vision": counts.get("requires_vision", 0),
                            "pieces": pieces,
                            "split_unit": any(u.split for u in group),
                            "related_block_ids": ",".join(block.related_block_ids),
                        },
                    )
                )
        return documents


def chunk_report(documents: list[Document], count: PieceCounter, max_pieces: int = MAX_PIECES) -> dict:
    """Independent re-measurement of the text that will be embedded."""
    pieces = [count(d.page_content) for d in documents]
    words = [len(d.page_content.split()) for d in documents]
    over = [p for p in pieces if p > max_pieces]
    status = Counter(d.metadata.get("chunk_status", "?") for d in documents)
    return {
        "chunks": len(documents),
        "pieces_min": min(pieces) if pieces else 0,
        "pieces_median": statistics.median(pieces) if pieces else 0,
        "pieces_max": max(pieces) if pieces else 0,
        "words_median": statistics.median(words) if words else 0,
        "over_limit": len(over),
        "over_limit_share": (len(over) / len(pieces)) if pieces else 0.0,
        "split_unit_chunks": sum(1 for d in documents if d.metadata.get("split_unit")),
        "chunk_status": dict(status),
    }


def math_chunks_for_pdf(
    pdf_path: Path, course_id: str, count: PieceCounter, pages: Iterable[int] | None = None,
    max_pieces: int = MAX_PIECES, target_words: int = TARGET_WORDS,
) -> list[Document]:
    """Native extraction -> Phase 3 blocks -> math chunks (no API calls)."""
    import pymupdf as fitz

    from .native_extractor import NativeExtractor
    from .structure import build_structure

    pdf_path = Path(pdf_path)
    with fitz.open(pdf_path) as doc:
        selected = list(pages) if pages is not None else list(range(1, len(doc) + 1))
    extractions = list(NativeExtractor().extract_pages(pdf_path, selected))
    blocks = build_structure(pdf_path, extractions)
    return MathChunker(count, max_pieces, target_words).chunk_blocks(
        blocks, course_id, pdf_path.name, str(pdf_path.resolve())
    )
