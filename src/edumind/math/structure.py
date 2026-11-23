"""Phase 3: structured math content.

Turns a PDF plus its Phase 2 page extractions into *blocks* (Activité, Définition, Théorème,
Propriété, Exemple, Exercice, ...) carrying chapter/section metadata, the Phase 2 items that
sit inside each block, and the weakest reliability status of those items.

Design rules:
- Structure comes from PDF geometry (page banner, bold block markers, line boxes), never from guessing.
- A block is only as reliable as its weakest item. Vision pages are never marked reliable here
  (the vision backend is not validated yet).
- Everything is deterministic and additive: nothing in M1-M5 is touched.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import pymupdf as fitz

from .models import ExtractionError, ItemStatus, PageExtraction, PageStatus

BANNER_MAX_Y = 60.0  # lines entirely above this are the page banner
FOOTER_MIN_Y = 700.0  # printed page number sits below this
MARKER_SIZE = (11.0, 13.5)  # block markers are 12 pt bold
HEADING_MIN_SIZE = 18.0  # 20 pt bold = in-chapter heading
NUMBER_SIZE = (10.5, 13.5)  # exercise numbers are 12 pt Arial-Black digits (11 pt bold in some pages)
FULL_WIDTH_MARGIN = 20.0
CONTEXT_CHARS = 300
MAX_RELATED = 3

BLOCK_TYPES = {
    "activité": "activity",
    "activités préliminaires": "activity",
    "activite": "activity",
    "définition": "definition",
    "définitions": "definition",
    "théorème": "theorem",
    "théorèmes": "theorem",
    "propriété": "property",
    "propriétés": "property",
    "corollaire": "corollary",
    "corollaires": "corollary",
    "exemple": "example",
    "exemples": "example",
    "exercice": "exercise",
    "exercices": "exercise",
    "remarque": "remark",
    "remarques": "remark",
    "application": "application",
    "méthode": "method",
    "notation": "notation",
    "notations": "notation",
    "vocabulaire": "vocabulary",
    "solution": "solution",
    "retenons": "summary",
    "commentaires": "comment",
    "commentaire": "comment",
}
CONCEPT_TYPES = {"definition", "theorem", "property", "corollary", "method", "notation"}
PRACTICE_TYPES = {"activity", "exercise", "example", "solution", "application"}

_MARKER_RE = re.compile(
    r"^(activités? préliminaires?|activit[ée]s?|définitions?|théorèmes?|propriétés?|corollaires?|exemples?|"
    r"exercices?|remarques?|application|méthode|notations?|vocabulaire|solution|retenons|commentaires?)"
    r"(?![A-Za-zÀ-ÿ])\s*(\d+)?",
    re.IGNORECASE,
)
_SECTION_PATTERNS = (
    ("resume_du_cours", re.compile(r"r[ée]sum[ée] du cours", re.IGNORECASE)),
    ("activites_preliminaires", re.compile(r"activit[ée]s pr[ée]liminaires", re.IGNORECASE)),
    ("exercices", re.compile(r"exercices et probl[èe]mes", re.IGNORECASE)),
    ("apercu_historique", re.compile(r"aper[çc]u historique", re.IGNORECASE)),
    ("avec_ordinateur", re.compile(r"avec l.ordinateur", re.IGNORECASE)),
    ("cours", re.compile(r"^cours\s*$", re.IGNORECASE)),
)
_SEVERITY = {ItemStatus.RELIABLE: 0, ItemStatus.UNCERTAIN: 1, ItemStatus.REQUIRES_VISION: 2}
_STATUS_NAMES = ("reliable", "uncertain", "requires_vision")


@dataclass(frozen=True)
class Banner:
    chapter_number: int | None
    chapter_title: str | None
    section: str | None
    printed_page: int | None


@dataclass
class Line:
    page: int
    text: str
    bbox: tuple[float, float, float, float]
    bold: bool
    size: float
    column: int  # 0 left, 1 right, -1 full width


@dataclass
class MathBlock:
    block_id: str
    block_type: str  # activity | definition | theorem | ... | heading | text
    label: str  # text of the marker, e.g. "Activité 3"
    number: int | None
    chapter_number: int | None
    chapter_title: str | None
    section: str | None
    pages: list[int]
    printed_pages: list[int | None]
    text: str
    items: list[dict] = field(default_factory=list)
    status: str = "no_math"  # no_math | reliable | uncertain | requires_vision (weakest item)
    status_counts: dict = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    context_before: str = ""
    context_after: str = ""
    chapter_title_printed: str | None = None  # banner title as printed, when the book's own banner disagrees
    related_block_ids: list[str] = field(default_factory=list)
    linked_by: str = "proximity"
    bboxes: list[tuple[int, tuple[float, float, float, float]]] = field(default_factory=list)
    # in-memory only (not serialised): the block's lines in reading order and, per item, the line it sits on
    line_entries: list[Line] = field(default_factory=list, repr=False)
    item_lines: list[Line] = field(default_factory=list, repr=False)

    def to_dict(self) -> dict:
        return {
            "block_id": self.block_id,
            "block_type": self.block_type,
            "label": self.label,
            "number": self.number,
            "chapter_number": self.chapter_number,
            "chapter_title": self.chapter_title,
            "section": self.section,
            "chapter_title_printed": self.chapter_title_printed,
            "pages": self.pages,
            "printed_pages": self.printed_pages,
            "text": self.text,
            "items": self.items,
            "status": self.status,
            "status_counts": self.status_counts,
            "reasons": self.reasons,
            "context_before": self.context_before,
            "context_after": self.context_after,
            "related_block_ids": self.related_block_ids,
            "linked_by": self.linked_by,
            "bboxes": [{"page": p, "bbox": list(b)} for p, b in self.bboxes],
        }


# --------------------------------------------------------------------------- page reading


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace(" ", " ")).strip()


def read_lines(page: fitz.Page, page_number: int) -> list[Line]:
    width = page.rect.width
    mid = width / 2
    lines: list[Line] = []
    for block in page.get_text("dict")["blocks"]:
        for ln in block.get("lines", []):
            spans = [s for s in ln["spans"] if s["text"].strip()]
            if not spans:
                continue
            text = _clean("".join(s["text"] for s in ln["spans"]))
            if not text:
                continue
            x0, y0, x1, y1 = (float(v) for v in ln["bbox"])
            first = spans[0]
            if x0 < mid - FULL_WIDTH_MARGIN and x1 > mid + FULL_WIDTH_MARGIN:
                column = -1
            else:
                column = 0 if (x0 + x1) / 2 < mid else 1
            lines.append(
                Line(page_number, text, (x0, y0, x1, y1), any(k in first["font"].lower() for k in ("bold", "black")), float(first["size"]), column)
            )
    return lines


def parse_banner(lines: list[Line]) -> Banner:
    banner_lines = [l for l in lines if l.bbox[3] < BANNER_MAX_Y]
    footer = [l for l in lines if l.bbox[1] > FOOTER_MIN_Y and re.fullmatch(r"\d{1,3}", l.text)]
    printed = int(footer[0].text) if footer else None
    number: int | None = None
    section: str | None = None
    title: list[str] = []
    for l in sorted(banner_lines, key=lambda l: (round(l.bbox[1]), l.bbox[0])):
        if re.fullmatch(r"\d{1,2}", l.text) and number is None:
            number = int(l.text)
            continue
        matched = next((name for name, rx in _SECTION_PATTERNS if rx.search(l.text)), None)
        if matched and section is None:
            section = matched
            continue
        if matched:
            continue
        title.append(l.text)
    joined = _clean(" ".join(title))
    if number is not None:  # a duplicate of the chapter number can be glued to the title ('Fonctions logarithmes 6')
        joined = re.sub(rf"\s+{number}$", "", joined)
    return Banner(number, joined or None, section, printed)


def is_two_column(lines: list[Line]) -> bool:
    """True only when long text lines start in BOTH halves (short math fragments do not count)."""
    mid = 283.0
    body = [l for l in lines if BANNER_MAX_Y <= l.bbox[3] and l.bbox[1] <= FOOTER_MIN_Y and len(l.text) > 25]
    left = [l for l in body if l.bbox[2] < mid + 10]
    right = [l for l in body if mid + 5 <= l.bbox[0] <= mid + 40]
    return len(left) >= 8 and len(right) >= 8


def reading_order(lines: list[Line]) -> list[Line]:
    """Single-column pages: top to bottom. Two-column pages: full-width lines separate bands and
    inside a band the left column is read before the right one."""
    body = [l for l in lines if BANNER_MAX_Y <= l.bbox[3] and l.bbox[1] <= FOOTER_MIN_Y]

    def key(l: Line) -> tuple[float, float]:
        return (round(l.bbox[1] - (5.0 if l.bold else 0.0), 1), l.bbox[0])  # a marker sorts before text on its row

    if not is_two_column(lines):
        return sorted(body, key=key)
    body.sort(key=key)
    ordered: list[Line] = []
    band: list[Line] = []

    def flush() -> None:
        ordered.extend(sorted((l for l in band if l.column == 0), key=key))
        ordered.extend(sorted((l for l in band if l.column == 1), key=key))
        band.clear()

    for l in body:
        if l.column == -1:
            flush()
            ordered.append(l)
        else:
            band.append(l)
    flush()
    return ordered


def _marker(line: Line, section: str | None) -> tuple[str, str, int | None] | None:
    """Return (block_type, label, number) when the line starts a new block."""
    if not line.bold:
        return None
    if line.size >= HEADING_MIN_SIZE:
        return "heading", line.text, None
    if MARKER_SIZE[0] <= line.size <= MARKER_SIZE[1]:
        m = _MARKER_RE.match(line.text)
        if m:
            key = m.group(1).lower()
            key = "activité" if key.startswith("activit") and "préliminaire" not in key else key
            block_type = BLOCK_TYPES.get(key) or BLOCK_TYPES.get(key.rstrip("s"))
            if block_type:
                number = int(m.group(2)) if m.group(2) else None
                return block_type, line.text, number
    if (
        NUMBER_SIZE[0] <= line.size <= NUMBER_SIZE[1]
        and (line.bbox[0] < 85 or 283 <= line.bbox[0] < 315)  # left or right column margin
        and re.fullmatch(r"\d{1,2}", line.text)
        and section in {"exercices", "activites_preliminaires"}
    ):
        return ("exercise" if section == "exercices" else "activity"), f"{line.text}", int(line.text)
    return None


# --------------------------------------------------------------------------- building


def _assign_item(item_bbox, lines: list[tuple[Line, int]]) -> int | None:
    """Index of the line the item sits on (largest overlap, then nearest centre within 30 pt)."""
    ix0, iy0, ix1, iy1 = item_bbox
    best, best_area = None, 0.0
    for idx, (l, _) in enumerate(lines):
        x0, y0, x1, y1 = l.bbox
        w = min(ix1, x1) - max(ix0, x0)
        h = min(iy1, y1) - max(iy0, y0)
        if w > 0 and h > 0 and w * h > best_area:
            best, best_area = idx, w * h
    if best is not None:
        return best
    cx, cy = (ix0 + ix1) / 2, (iy0 + iy1) / 2
    nearest, dist = None, 30.0
    for idx, (l, _) in enumerate(lines):
        x0, y0, x1, y1 = l.bbox
        d = max(x0 - cx, 0, cx - x1) ** 2 + max(y0 - cy, 0, cy - y1) ** 2
        if d**0.5 < dist:
            nearest, dist = idx, d**0.5
    return nearest


def _norm_title(text: str) -> str:
    return re.sub(r"[^a-zà-ÿ0-9]+", " ", text.lower()).strip()


def _opener_title(lines: list[Line]) -> str:
    """Title printed in large type on a chapter opening page (decorative 'Chapitre'/number lines dropped)."""
    parts = [
        l.text
        for l in sorted(lines, key=lambda l: (round(l.bbox[1]), l.bbox[0]))
        if HEADING_MIN_SIZE <= l.size < 40
        and not re.fullmatch(r"\d{1,2}|chapitre|plan du chapitre", l.text.strip(), re.IGNORECASE)
    ]
    return _norm_title(" ".join(parts))


def _resolve_banners(
    page_lines: dict[int, list[Line]], banners: dict[int, Banner]
) -> tuple[dict[int, Banner], dict[int, str]]:
    """Fill a missing chapter title from the previous page of the same chapter, give chapter opening
    pages (no banner, a large title matching the next page's chapter title) that chapter, and smooth a
    page whose printed title differs from both neighbours of the same chapter number (the book itself
    prints 'Probabilités' on two pages of the 'Variables aléatoires réelles' chapter). Returns the
    resolved banners and, for smoothed pages, the title as printed."""
    resolved: dict[int, Banner] = {}
    printed: dict[int, str] = {}
    last = Banner(None, None, None, None)
    numbers = sorted(banners)
    for number in numbers:
        b = banners[number]
        title = b.chapter_title
        if b.section and b.chapter_number is not None and not title and last.chapter_number == b.chapter_number:
            title = last.chapter_title
        b = Banner(b.chapter_number, title, b.section, b.printed_page)
        if b.chapter_number is None and b.section is None:
            nxt = banners.get(number + 1)
            if nxt and nxt.chapter_title:
                heading = _opener_title(page_lines[number])
                wanted = _norm_title(nxt.chapter_title)
                if heading and (heading == wanted or heading.startswith(wanted) or wanted.startswith(heading)):
                    b = Banner(nxt.chapter_number, nxt.chapter_title, "chapter_opening", b.printed_page)
        if b.chapter_number is not None or b.section:
            last = b
        resolved[number] = b
    for number in numbers:
        b, before, after = resolved[number], resolved.get(number - 1), resolved.get(number + 1)
        if (
            b.chapter_number is not None
            and b.section != "chapter_opening"
            and before and after
            and before.chapter_number == after.chapter_number == b.chapter_number
            and before.chapter_title == after.chapter_title
            and b.chapter_title != before.chapter_title
        ):
            printed[number] = b.chapter_title or ""
            resolved[number] = Banner(b.chapter_number, before.chapter_title, b.section, b.printed_page)
    return resolved, printed


def build_structure(pdf_path: Path, extractions: Iterable[PageExtraction]) -> list[MathBlock]:
    pdf_path = Path(pdf_path)
    try:
        doc = fitz.open(pdf_path)
    except Exception as error:
        raise ExtractionError(f"Cannot open PDF '{pdf_path}': {error}") from error
    blocks: list[MathBlock] = []
    # per-block line bookkeeping, kept outside the dataclass
    block_lines: dict[str, list[tuple[Line, int]]] = {}
    unlocated: dict[int, list] = {}
    open_block: MathBlock | None = None
    counter = 0

    with doc:
        ordered_extractions = sorted(extractions, key=lambda e: e.page_number)
        page_lines: dict[int, list[Line]] = {}
        page_banners: dict[int, Banner] = {}
        for extraction in ordered_extractions:
            if not 1 <= extraction.page_number <= len(doc):
                raise ExtractionError(f"Page {extraction.page_number} is out of range (1-{len(doc)})")
        # banners of the neighbouring pages are needed to resolve opening pages and noisy banners
        wanted = {n + d for e in ordered_extractions for n in (e.page_number,) for d in (-1, 0, 1)}
        for number in sorted(n for n in wanted if 1 <= n <= len(doc)):
            page_lines[number] = read_lines(doc[number - 1], number)
            page_banners[number] = parse_banner(page_lines[number])
        page_banners, printed_titles = _resolve_banners(page_lines, page_banners)
        for extraction in ordered_extractions:
            number = extraction.page_number
            lines = page_lines[number]
            banner = page_banners[number]
            ordered = reading_order(lines)
            page_line_blocks: list[tuple[Line, MathBlock]] = []
            for line in ordered:
                marker = _marker(line, banner.section)
                if marker:
                    counter += 1
                    block_type, label, num = marker
                    open_block = MathBlock(
                        block_id=f"p{number:04d}-b{counter:04d}",
                        block_type=block_type,
                        label=label,
                        number=num,
                        chapter_number=banner.chapter_number,
                        chapter_title=banner.chapter_title,
                        section=banner.section,
                        pages=[number],
                        printed_pages=[banner.printed_page],
                        text="",
                        chapter_title_printed=printed_titles.get(number),
                    )
                    blocks.append(open_block)
                    block_lines[open_block.block_id] = []
                elif (
                    open_block is None
                    or open_block.chapter_number != banner.chapter_number
                    or open_block.section != banner.section
                ):
                    counter += 1
                    open_block = MathBlock(
                        block_id=f"p{number:04d}-b{counter:04d}",
                        block_type="text",
                        label="",
                        number=None,
                        chapter_number=banner.chapter_number,
                        chapter_title=banner.chapter_title,
                        section=banner.section,
                        pages=[number],
                        printed_pages=[banner.printed_page],
                        text="",
                        chapter_title_printed=printed_titles.get(number),
                    )
                    blocks.append(open_block)
                    block_lines[open_block.block_id] = []
                if number not in open_block.pages:
                    open_block.pages.append(number)
                    open_block.printed_pages.append(banner.printed_page)
                block_lines[open_block.block_id].append((line, number))
                page_line_blocks.append((line, open_block))

            # assign Phase 2 items of this page to blocks
            page_pairs = [(l, number) for l, _ in page_line_blocks]
            vision_page = extraction.status in (PageStatus.VISION_OK,)
            for item in extraction.items:
                d = item.to_dict()
                if item.bbox is None:
                    unlocated.setdefault(number, []).append(d)
                    continue
                idx = _assign_item(item.bbox, page_pairs)
                if idx is None:
                    unlocated.setdefault(number, []).append(d)  # banner/footer/margin items
                    continue
                owner = page_line_blocks[idx][1]
                d["vision_page"] = vision_page
                owner.items.append(d)
                owner.item_lines.append(page_line_blocks[idx][0])

    # text, bboxes, status
    for block in blocks:
        entries = block_lines[block.block_id]
        block.text = "\n".join(l.text for l, _ in entries)
        block.line_entries = [l for l, _ in entries]
        per_page: dict[int, list[float]] = {}
        for l, p in entries:
            box = per_page.setdefault(p, list(l.bbox))
            box[0], box[1] = min(box[0], l.bbox[0]), min(box[1], l.bbox[1])
            box[2], box[3] = max(box[2], l.bbox[2]), max(box[3], l.bbox[3])
        block.bboxes = [(p, tuple(round(v, 1) for v in b)) for p, b in sorted(per_page.items())]
        _finalise_status(block)

    _link_context(blocks)
    return blocks


def _finalise_status(block: MathBlock) -> None:
    counts = {name: 0 for name in _STATUS_NAMES}
    for it in block.items:
        counts[it["status"]] += 1
    block.status_counts = counts
    if not block.items:
        block.status = "no_math"
        return
    worst = max((ItemStatus(it["status"]) for it in block.items), key=lambda s: _SEVERITY[s])
    block.status = worst.value
    if any(it.get("vision_page") for it in block.items) and block.status == "reliable":
        block.status = "uncertain"  # vision output is not validated yet: never reported as reliable
        block.reasons.append("vision_unvalidated")
    if block.status != "reliable":
        weak = sorted({r for it in block.items if it["status"] != "reliable" for r in it["reasons"]})
        block.reasons.extend(r for r in weak if r not in block.reasons)


def _link_context(blocks: list[MathBlock]) -> None:
    for i, block in enumerate(blocks):
        prev_text = next((b.text for b in reversed(blocks[:i]) if b.text.strip() and b.chapter_number == block.chapter_number), "")
        next_text = next((b.text for b in blocks[i + 1 :] if b.text.strip() and b.chapter_number == block.chapter_number), "")
        block.context_before = prev_text[-CONTEXT_CHARS:]
        block.context_after = next_text[:CONTEXT_CHARS]
        if block.block_type in PRACTICE_TYPES and block.chapter_number is not None:
            candidates = [
                b
                for b in blocks
                if b.block_type in CONCEPT_TYPES
                and b.chapter_number == block.chapter_number
                and min(abs(p - q) for p in b.pages for q in block.pages) <= 1
            ]
            candidates.sort(key=lambda b: (min(abs(p - q) for p in b.pages for q in block.pages), b.block_id))
            block.related_block_ids = [b.block_id for b in candidates[:MAX_RELATED]]


def write_jsonl(blocks: Iterable[MathBlock], path: Path) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(path, "w", encoding="utf-8") as handle:
        for block in blocks:
            handle.write(json.dumps(block.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    return count
