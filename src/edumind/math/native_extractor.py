"""Native (offline, free) math extraction from the PDF text layer.

Principles
- Never guess. An item is ``reliable`` only with positive evidence that it is complete: every glyph
  was read from a trustworthy font, scripts are attached to the character on their left, big-operator
  limits are grouped, bars/arrows/graphics around it are accounted for, no foreign glyph sits inside its
  extent and the result passes LaTeX validation. Everything else keeps the text as read and is marked
  ``uncertain`` (something may be missing) or ``requires_vision`` (native cannot rebuild the structure).
- Layout is rebuilt per character, not per PDF span: a span is split wherever glyphs of another span are
  interleaved inside it, and reading order follows glyph ink, not span boxes.
- Glyphs from MathType/TeX private-encoding fonts are decoded to wrong ASCII by PDF text extraction, so
  they are replaced by an explicit marker (never kept).
- ``original_text`` is exactly what the existing PDFLoader would produce so the old and new pipelines can
  be compared; normalizations (``In`` -> ``ln``) keep the text as read in ``MathItem.raw_text``.
"""

from __future__ import annotations

import re
import statistics
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable, Iterator

import pymupdf as fitz

from edumind.ingestion.text_cleaner import clean_text

from .latex_validator import validate_latex
from .models import (
    ExtractionError,
    FormulaExtractor,
    ItemStatus,
    MathItem,
    PageExtraction,
    PageStatus,
)

UNKNOWN_MARK = "⟦?⟧"  # ⟦?⟧
PRIVATE_FONT_RE = re.compile(
    r"^(MT[\w-]*|MM\w+|CM(SY|MI|EX|R|BX|TT)\w*|MSAM\w*|MSBM\w*|Mathematica\d*|MathematicalPi[\w-]*|Euclid[\w-]*)$",
    re.IGNORECASE,
)
STRUCTURAL = set("⎡⎢⎣⎤⎥⎦⎛⎜⎝⎞⎟⎠⎧⎨⎩⎪⎫⎬⎭⌠⌡⎰⎱⎲⎳√")
DELIMITERS = set("()[]{}|‖⟨⟩") | set("⎡⎢⎣⎤⎥⎦⎛⎜⎝⎞⎟⎠⎧⎨⎩⎪⎫⎬⎭")
BIG_OPERATORS = ("∫", "∑", "∏")
X_HEIGHT_CHARS = set("acemnorsuvwxz")
DESCENDER_CHARS = set("gjpqyQ,;_()[]{}|/") | set("βγζημξρςφχψ")
MATH_CHARS = set("∫∑∏∞≤≥≠≈∈∉⊂⊃⊆⊇∪∩∀∃→↦⇒⇔±×÷∂∆∇−·∅") | set(
    "αβγδεζηθικλμνξπρσςτυφχψωΓΔΘΛΞΠΣΦΨΩℝℕℤℚℂ"
)
PRIVATE_USE_RE = re.compile("[\ue000-\uf8ff\ufffd]")
PROSE_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]{3,}")
MATH_WORDS = {"sin", "cos", "tan", "cot", "log", "exp", "lim", "max", "min", "sup", "inf", "det", "dim", "ker", "deg", "mod", "arg", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh"}
FRENCH_SHORT = {"et", "ou", "de", "du", "si", "un", "une", "le", "la", "les", "en", "au", "ni", "où", "par", "sur", "que", "pour", "dans", "avec", "est", "sont", "tel", "telle"}

# Reasons meaning "the native layer cannot rebuild this structure" -> requires_vision.
# Everything else that blocks `reliable` only means "something may be missing" -> uncertain.
VISION_REASONS = {
    "private_math_font", "structural_glyph", "private_use_glyph", "fraction_bar", "overline_glyph",
    "overline_unresolved", "radical_bar", "vector_graphic", "ambiguous_limit_owner",
}

LATEX_SYMBOLS = {
    "−": "-", "–": "-", "×": r"\times ", "·": r"\cdot ", "÷": r"\div ", "±": r"\pm ",
    "≤": r"\leq ", "≥": r"\geq ", "≠": r"\neq ", "≈": r"\approx ", "∞": r"\infty ",
    "∈": r"\in ", "∉": r"\notin ", "⊂": r"\subset ", "⊃": r"\supset ", "⊆": r"\subseteq ",
    "⊇": r"\supseteq ", "∪": r"\cup ", "∩": r"\cap ", "∀": r"\forall ", "∃": r"\exists ",
    "→": r"\to ", "↦": r"\mapsto ", "⇒": r"\Rightarrow ", "⇔": r"\Leftrightarrow ",
    "∂": r"\partial ", "∇": r"\nabla ", "∅": r"\emptyset ", "∫": r"\int ", "∑": r"\sum ",
    "∏": r"\prod ", "ℝ": r"\mathbb{R}", "ℕ": r"\mathbb{N}", "ℤ": r"\mathbb{Z}",
    "ℚ": r"\mathbb{Q}", "ℂ": r"\mathbb{C}", "∆": r"\Delta ", "Δ": r"\Delta ",
    "α": r"\alpha ", "β": r"\beta ", "γ": r"\gamma ", "δ": r"\delta ", "ε": r"\varepsilon ",
    "ζ": r"\zeta ", "η": r"\eta ", "θ": r"\theta ", "ι": r"\iota ", "κ": r"\kappa ",
    "λ": r"\lambda ", "μ": r"\mu ", "ν": r"\nu ", "ξ": r"\xi ", "π": r"\pi ", "ρ": r"\rho ",
    "σ": r"\sigma ", "ς": r"\varsigma ", "τ": r"\tau ", "υ": r"\upsilon ", "φ": r"\varphi ",
    "χ": r"\chi ", "ψ": r"\psi ", "ω": r"\omega ", "Γ": r"\Gamma ", "Θ": r"\Theta ",
    "Λ": r"\Lambda ", "Ξ": r"\Xi ", "Π": r"\Pi ", "Σ": r"\Sigma ", "Φ": r"\Phi ",
    "Ψ": r"\Psi ", "Ω": r"\Omega ",
}
ASCII_ESCAPES = {"{": r"\{", "}": r"\}", "%": r"\%", "&": r"\&", "#": r"\#", "_": r"\_", "$": r"\$"}
FUNCTION_NAMES = re.compile(r"(?<![A-Za-z\\])(sin|cos|tan|ln|log|exp|lim)(?![A-Za-z])")


@dataclass
class Span:
    text: str
    font: str
    size: float
    x0: float
    y0: float
    x1: float
    y1: float
    baseline: float
    ix0: float | None = None  # ink extent: first/last non-space glyph (spans often carry padding spaces)
    ix1: float | None = None
    glyphs: tuple[tuple[str, float, float], ...] | None = None  # (char, x0, x1) of every non-space glyph

    @property
    def ink_x0(self) -> float:
        if self.ix0 is not None:
            return self.ix0
        lead = len(self.text) - len(self.text.lstrip())
        return self.x0 + lead * (self.x1 - self.x0) / max(len(self.text), 1)  # estimate from average glyph width

    @property
    def ink_x1(self) -> float:
        if self.ix1 is not None:
            return self.ix1
        trail = len(self.text) - len(self.text.rstrip())
        return self.x1 - trail * (self.x1 - self.x0) / max(len(self.text), 1)

    @property
    def font_name(self) -> str:
        return self.font.split("+")[-1]

    def _tall(self) -> bool:
        """Glyphs whose ink is not predictable from baseline and size: use the whole font box."""
        text = self.text.strip()
        return (
            not text
            or self.is_private
            or self.font_name.lower().startswith("symbol")
            or any(c in STRUCTURAL or c in DELIMITERS or c in BIG_OPERATORS for c in text)
        )

    @property
    def ink_y0(self) -> float:
        """Estimated top of the glyph ink (cap height / x-height), never above the font box.

        Font boxes of consecutive lines overlap with tight leading even though the glyphs never touch.
        The estimate is deliberately generous (capital height whenever a tall letter may be present).
        """
        if self._tall():
            return self.y0
        low = all(c in X_HEIGHT_CHARS for c in self.text.strip())
        return max(self.y0, self.baseline - (0.54 if low else 0.74) * self.size)

    @property
    def ink_y1(self) -> float:
        if self._tall():
            return self.y1
        deep = any(c in DESCENDER_CHARS for c in self.text.strip())
        return min(self.y1, self.baseline + (0.21 if deep else 0.03) * self.size)

    @property
    def is_private(self) -> bool:
        return bool(PRIVATE_FONT_RE.match(self.font_name))


@dataclass
class Element:
    span: Span
    script: str | None = None  # None (base) | "sup" | "sub"
    small_inline: bool = False  # short small-font span left on the baseline (could be a lost script)
    base: Span | None = None  # the base glyph run this script belongs to


@dataclass
class Segment:
    elements: list[Element]
    orphan: bool = False
    reasons: set[str] = field(default_factory=set)
    soft_reasons: set[str] = field(default_factory=set)  # only matter if the segment is mathematical
    overlines: list[tuple[Span, int, int]] = field(default_factory=list)  # (span, first ink glyph, end) under a bar
    fraction_bars: list[tuple[float, float, float]] = field(default_factory=list)  # bars this piece is part of

    @property
    def x0(self) -> float:
        return min(e.span.x0 for e in self.elements)

    @property
    def x1(self) -> float:
        return max(e.span.x1 for e in self.elements)

    @property
    def ink_x0(self) -> float:
        return min(e.span.ink_x0 for e in self.elements)

    @property
    def ink_x1(self) -> float:
        return max(e.span.ink_x1 for e in self.elements)

    @property
    def y0(self) -> float:
        return min(e.span.y0 for e in self.elements)

    @property
    def y1(self) -> float:
        return max(e.span.y1 for e in self.elements)

    @property
    def ink_y0(self) -> float:
        return min(e.span.ink_y0 for e in self.elements)

    @property
    def ink_y1(self) -> float:
        return max(e.span.ink_y1 for e in self.elements)

    @property
    def baseline(self) -> float:
        bases = [e.span for e in self.elements if e.script is None] or [e.span for e in self.elements]
        return statistics.mean(s.baseline for s in bases)

    @property
    def size(self) -> float:
        bases = [e.span.size for e in self.elements if e.script is None] or [e.span.size for e in self.elements]
        return max(bases)

    @property
    def text_size(self) -> float:
        """Size of the running text, ignoring enlarged brackets / big operators (which would inflate ``size``)."""
        bases = [
            e.span.size for e in self.elements
            if e.script is None and not (e.span.is_private or e.span._tall())
        ]
        return max(bases) if bases else self.size


def _weighted_body_size(spans: list[Span]) -> float:
    sizes: list[float] = []
    for s in spans:
        sizes.extend([round(s.size, 1)] * max(len(s.text.strip()), 1))
    return statistics.median(sizes)


# --------------------------------------------------------------------------- script attachment
def _is_enlarged(base: Span, body: float) -> bool:
    """Big operators and enlarged brackets: their scripts are far smaller than they are, while the
    full-size content standing next to them (integrand, '+' after a bracket) is not a script."""
    text = base.text.strip()
    return text in BIG_OPERATORS or (bool(text) and set(text) <= DELIMITERS and base.size > 1.2 * body)


def _attach_scripts(spans: list[Span], body: float) -> dict[int, tuple[str, int, bool]]:
    """Decide, relative to the *local* base glyph run (not the page body size), which spans are scripts.

    Returns ``{span index: (kind, root base index, ambiguous_owner)}``. A script is smaller than its base,
    sits right after it and is shifted off its baseline; consecutive script glyphs (``k = n``) continue a run
    so that big-operator limits are grouped as one unit.
    """
    order = sorted(range(len(spans)), key=lambda i: (-spans[i].size, spans[i].ink_x0))
    attached: dict[int, tuple[str, int, bool]] = {}
    done: list[int] = []
    for i in order:
        s = spans[i]
        if len(s.text.strip()) > 12:
            done.append(i)
            continue
        cands: list[tuple[float, str, int, bool]] = []  # (dist, kind, root, is_stacked)
        for j in done:
            b = spans[j]
            gap = s.ink_x0 - b.ink_x1
            if j in attached:  # continuation of a script run (same size/baseline, contiguous)
                kind, root, _ = attached[j]
                if (
                    abs(s.baseline - b.baseline) < 0.2 * s.size
                    and -1.0 <= gap <= 0.5 * s.size
                    and 0.7 * b.size <= s.size <= 1.15 * b.size
                ):
                    cands.append((abs(gap), kind, root, False))
                continue
            is_op = b.text.strip() in BIG_OPERATORS
            if not b.text.strip() or s.size > (0.6 if _is_enlarged(b, body) else 0.93) * b.size:
                continue
            dy = s.baseline - b.baseline
            min_dy = (0.1 if is_op else 0.2) * b.size
            if min_dy <= abs(dy) <= 0.95 * b.size and -0.3 * b.size <= gap <= 0.6 * b.size:
                cands.append((abs(gap) + abs(dy), "sup" if dy < 0 else "sub", j, False))
            elif (
                b.text.strip() in ("∑", "∏")
                and b.x0 - 3 <= (s.x0 + s.x1) / 2 <= b.x1 + 3
                and 0.25 * b.size <= abs(dy) <= 1.6 * b.size
            ):  # limits stacked above/below a big operator
                cands.append((abs(dy) / 10, "sup" if dy < 0 else "sub", j, True))
        if cands:
            cands.sort(key=lambda c: c[0])
            best = cands[0]
            ambiguous = (
                best[3]
                and len(cands) > 1
                and cands[1][3]
                and cands[1][2] != best[2]
                and cands[1][0] < 1.4 * max(best[0], 1e-6)
            )
            attached[i] = (best[1], best[2], ambiguous)
        done.append(i)
    return attached


# --------------------------------------------------------------------------- segments
def build_segments(
    spans: list[Span],
    bars: list[tuple[float, float, float]] | None = None,
    graphics: list[tuple[float, float, float, float]] | None = None,
) -> list[Segment]:
    """Group page spans into horizontal segments, attaching scripts to their bases."""
    spans = [s for s in spans if s.text.strip()]
    if not spans:
        return []
    body = _weighted_body_size(spans)
    attached = _attach_scripts(spans, body)
    roots = {root for _, root, _ in attached.values()}
    small = [s for i, s in enumerate(spans) if i not in attached and s.size < 0.82 * body and i not in roots]
    bases = [s for i, s in enumerate(spans) if i not in attached and (s.size >= 0.82 * body or i in roots)]

    rows: list[list[Element]] = []
    for s in sorted(bases, key=lambda t: (t.baseline, t.x0)):
        for row in rows:
            ref = statistics.mean(e.span.baseline for e in row)
            if abs(s.baseline - ref) <= 0.4 * max(body, s.size):
                row.append(Element(s))
                break
        else:
            rows.append([Element(s)])

    row_of: dict[int, list[Element]] = {}
    for row in rows:
        for e in row:
            row_of[id(e.span)] = row
    ambiguous_owner: set[int] = set()
    for i, (kind, root, amb) in sorted(attached.items(), key=lambda kv: spans[kv[0]].ink_x0):
        row = row_of.get(id(spans[root]))
        element = Element(spans[i], kind, base=spans[root])
        if row is None:
            rows.append([element])
            continue
        row.append(element)
        if amb:
            ambiguous_owner.add(id(spans[i]))

    orphans: list[Span] = []
    for sc in sorted(small, key=lambda t: (t.baseline, t.x0)):
        same_baseline_row: list[Element] | None = None
        for row in rows:
            for e in row:
                b = e.span
                dy = sc.baseline - b.baseline
                gap = sc.ink_x0 - b.ink_x1
                if e.script is None and abs(dy) < 0.2 * b.size and -2.0 <= gap <= 3.0 * b.size:
                    same_baseline_row = row
        if same_baseline_row is not None:
            same_baseline_row.append(Element(sc, small_inline=len(sc.text.strip()) <= 3))
        else:
            orphans.append(sc)

    segments: list[Segment] = []
    for row in rows:
        ordered = sorted(row, key=lambda e: (e.span.ink_x0, e.script is not None))
        current: list[Element] = []
        for el in ordered:
            if current:
                gap = el.span.ink_x0 - max(e.span.ink_x1 for e in current)
                if gap > 2.5 * body:
                    segments.append(Segment(current))
                    current = []
            current.append(el)
        if current:
            segments.append(Segment(current))
    for sc in orphans:
        seg = Segment([Element(sc)])
        if len(sc.text.strip()) <= 3:
            seg.orphan = True
        segments.append(seg)

    _flag_nested_glyphs(segments)
    for seg in segments:
        _annotate(seg)
        if any(id(e.span) in ambiguous_owner for e in seg.elements):
            seg.reasons.add("ambiguous_limit_owner")
    consumed = _resolve_bars(segments, bars or [], graphics or [], body)
    _mark_fractions(segments, bars or [])
    _mark_graphics(segments, bars or [], graphics or [], consumed)
    segments.sort(key=lambda g: (round(g.baseline / (0.5 * body)), g.x0))
    return segments


def _ink_text(seg: Segment) -> str:
    return "".join(e.span.text.strip() for e in seg.elements)


def _flag_nested_glyphs(segments: list[Segment]) -> None:
    """A short glyph run that sits *inside* another segment's extent but was not attached to it is a lost
    script / accent / bracket of that segment: it becomes an orphan and its host is flagged."""
    for g in segments:
        if len(g.elements) != 1 or g.elements[0].script is not None:
            continue
        sp = g.elements[0].span
        ink = sp.text.strip()
        if not ink or len(ink) > 3:
            continue
        for h in segments:
            if h is g:
                continue
            size = h.size
            if g.ink_x0 < h.ink_x0 - 0.15 * size or g.ink_x1 > h.ink_x1 + 0.15 * size:
                continue
            overlap = min(g.y1, h.y1) - max(g.y0, h.y0)
            if overlap < 0.3 * min(g.y1 - g.y0, h.y1 - h.y0):
                continue
            if abs(g.baseline - h.baseline) < 0.15 * min(g.size, size):
                continue  # same text row: a neighbour, not something hiding inside
            g.orphan = True
            h.reasons.add("foreign_glyph_inside")


def _annotate(seg: Segment) -> None:
    for e in seg.elements:
        if e.span.is_private:
            seg.reasons.add(f"private_math_font:{e.span.font_name}")
        if any(c in STRUCTURAL for c in e.span.text):
            seg.reasons.add("structural_glyph")
        if PRIVATE_USE_RE.search(e.span.text):
            seg.reasons.add("private_use_glyph")
    if seg.orphan:
        seg.reasons.add("orphan_script")
    if all(set(e.span.text.strip()) <= set("_‾¯ˉ―─-") and e.span.text.strip() for e in seg.elements) and any(
        c in "_‾¯ˉ" for e in seg.elements for c in e.span.text
    ):
        seg.reasons.add("overline_glyph")  # conjugate / segment / vector bar written as a text glyph
    if any(re.search(r" {3,}", e.span.text) for e in seg.elements):
        seg.reasons.add("blank_gap")
    if any(e.small_inline for e in seg.elements):
        seg.soft_reasons.add("small_inline_span")
    ordered = sorted(seg.elements, key=lambda e: e.span.ink_x0)
    for left, right in zip(ordered, ordered[1:]):
        if right.span.ink_x0 - left.span.ink_x1 > 1.0 * seg.size:
            seg.soft_reasons.add("inter_element_gap")  # a glyph (e.g. a '+') is absent from the text layer
            break


# --------------------------------------------------------------------------- bars (overlines, fractions)
def _short_spans_above(segments: list[Segment], bx0: float, bx1: float, by: float) -> bool:
    for seg in segments:
        for e in seg.elements:
            sp = e.span
            if len(sp.text.strip()) > 25:
                continue
            overlap = min(bx1, sp.ink_x1) - max(bx0, sp.ink_x0)
            if overlap < 0.5 * min(bx1 - bx0, max(sp.ink_x1 - sp.ink_x0, 0.1)):
                continue
            if -1.0 <= by - sp.y1 <= 0.8 * max(sp.size, 8.0):
                return True
    return False


def _resolve_bars(
    segments: list[Segment],
    bars: list[tuple[float, float, float]],
    graphics: list[tuple[float, float, float, float]],
    body: float,
) -> set[int]:
    """Associate thin strokes drawn above glyphs with those glyphs (overline / conjugate / segment bar).

    Evaluated per glyph run and per glyph ink extent, never against the segment bbox (tall brackets would
    swallow the bar). Rebuilt natively only when exactly one run is covered, every covered glyph is fully
    under the bar, no glyph is half covered and the bar ends line up with the glyph edges. Anything else is
    flagged (``overline_unresolved`` / ``radical_bar``) instead of guessed. Returns consumed bar indices.
    """
    consumed: set[int] = set()
    for bi, (bx0, bx1, by) in enumerate(bars):
        width = bx1 - bx0
        if width < 2.5 or width > 8 * body:
            continue
        hits: list[tuple[Segment, Element]] = []
        for seg in segments:
            for e in seg.elements:
                sp = e.span
                overlap = min(bx1, sp.ink_x1) - max(bx0, sp.ink_x0)
                if overlap < 0.3 * min(width, max(sp.ink_x1 - sp.ink_x0, 0.1)):
                    continue
                if 0.45 * sp.size <= sp.baseline - by <= 1.7 * sp.size:
                    hits.append((seg, e))
        if not hits:
            continue
        if _short_spans_above(segments, bx0, bx1, by):
            continue  # numerator above the bar: a fraction, handled by _mark_fractions
        consumed.add(bi)
        size = max(e.span.size for _, e in hits)
        if any(gx1 >= bx0 - 0.7 * size and gx1 <= bx0 + 0.4 * size and gy0 <= by + 1.5 and gy1 >= by - 1.5
               for gx0, gy0, gx1, gy1 in graphics) or any(
            "√" in e.span.text for _, e in hits
        ):
            for seg, _ in hits:
                seg.reasons.add("radical_bar")
            continue
        spans = {id(e.span): (seg, e) for seg, e in hits}
        resolved = False
        if len(spans) == 1:
            seg, e = next(iter(spans.values()))
            sp = e.span
            if e.script is None and sp.glyphs and not sp.is_private:
                covered: list[int] = []
                partial = False
                for k, (_, gx0, gx1) in enumerate(sp.glyphs):
                    frac = (min(bx1, gx1) - max(bx0, gx0)) / max(gx1 - gx0, 0.1)
                    if frac >= 0.85:
                        covered.append(k)
                    elif frac > 0.15:
                        partial = True
                if covered and not partial and covered == list(range(covered[0], covered[-1] + 1)):
                    first, last = sp.glyphs[covered[0]], sp.glyphs[covered[-1]]
                    if abs(bx0 - first[1]) <= 0.2 * sp.size and abs(bx1 - last[2]) <= 0.2 * sp.size:
                        seg.overlines.append((sp, covered[0], covered[-1] + 1))
                        resolved = True
        if resolved:
            continue
        tight = width <= 3 * size
        for seg, _ in hits:
            (seg.reasons if tight else seg.soft_reasons).add("overline_unresolved" if tight else "bar_adjacent")
    return consumed


def _mark_graphics(
    segments: list[Segment],
    bars: list[tuple[float, float, float]],
    graphics: list[tuple[float, float, float, float]],
    consumed: set[int] | None = None,
) -> None:
    """Vector drawings touching a segment may hide radicals, overlines, arrows or braces."""
    consumed = consumed or set()
    for seg in segments:
        for gx0, gy0, gx1, gy1 in graphics:
            if gx0 <= seg.x1 + 2 and gx1 >= seg.x0 - 2 and gy0 <= seg.y1 + 2 and gy1 >= seg.y0 - 2:
                seg.soft_reasons.add("vector_graphic")
                break
        for bi, (bx0, bx1, by) in enumerate(bars):
            if bi in consumed:
                continue
            overlap = min(bx1, seg.x1) - max(bx0, seg.x0)
            if overlap >= 0.5 * min(bx1 - bx0, seg.x1 - seg.x0) and (
                -1.0 <= seg.y0 - by <= 0.5 * seg.size or -1.0 <= by - seg.y1 <= 0.5 * seg.size
            ):
                seg.soft_reasons.add("bar_adjacent")
                break


def _mark_fractions(segments: list[Segment], bars: list[tuple[float, float, float]]) -> None:
    """A stacked fraction = a thin bar with short text directly above AND below it.

    Works on individual spans, so a numerator/denominator that was attached as a script
    (e.g. pi over 2 in an integral bound) still flags the segment that contains it.
    """
    items = [(seg, e.span) for seg in segments for e in seg.elements if len(e.span.text.strip()) <= 25]
    for bx0, bx1, by in bars:
        above: list[Segment] = []
        below: list[Segment] = []
        for seg, sp in items:
            overlap = min(bx1, sp.ink_x1) - max(bx0, sp.ink_x0)
            if overlap < 0.5 * min(bx1 - bx0, max(sp.ink_x1 - sp.ink_x0, 0.1)):
                continue
            lim = 0.8 * max(sp.size, 8.0)
            if -1.0 <= by - sp.y1 <= lim:
                above.append(seg)
            elif -1.0 <= sp.y0 - by <= lim:
                below.append(seg)
        if above and below:
            for seg in above + below:
                seg.reasons.add("fraction_bar")
                if (bx0, bx1, by) not in seg.fraction_bars:
                    seg.fraction_bars.append((bx0, bx1, by))


# --------------------------------------------------------------------------- neighbours -> items
# Reasons that describe a *fragment* (a fraction piece, a limit or index, a bar) whose owner is decided by
# geometry. Any other reason (private font, blank gap, structural glyph...) is never reassigned.
OWNERSHIP_SENSITIVE = {"fraction_bar", "bar_adjacent", "orphan_script", "vector_graphic"}
# an overline / conjugate bar typed as a run of underscore glyphs: it belongs to the text right under it, even when the
# text layer clustered it into the line above
OVERLINE_GLYPHS = set("_¯‾")


def _row_crossed_by_fraction(seg: Segment, other: Segment) -> bool:
    """A bar of ``other``'s fraction runs through ``seg``'s own row, within a few ems of it.

    This is what makes ``; a = 1`` (p55) or ``< 0.`` (p205) part of the fraction expression before it. A bar that
    lies above or below ``seg``'s ink (the previous or next line's fraction) does not.
    """
    for bx0, bx1, by in other.fraction_bars:
        if not (seg.ink_y0 - 0.1 * seg.size <= by <= seg.ink_y1 + 0.1 * seg.size):
            continue
        if max(bx0 - seg.ink_x1, seg.ink_x0 - bx1, 0.0) <= 3.0 * seg.size:
            return True
    return False


def _same_row_fraction_part(seg: Segment, other: Segment) -> bool:
    """``seg`` continues on the line of a fraction / radical part: ``; a = 1`` after ``f : x -> (2x-3)/(x+4)``."""
    if "fraction_bar" in other.reasons and _row_crossed_by_fraction(seg, other):
        return True
    if "radical_bar" in other.reasons:
        overlap = min(seg.ink_y1, other.ink_y1) - max(seg.ink_y0, other.ink_y0)
        if overlap >= 0.2 * min(seg.ink_y1 - seg.ink_y0, other.ink_y1 - other.ink_y0):
            return max(other.ink_x0 - seg.ink_x1, seg.ink_x0 - other.ink_x1, 0.0) <= 3.0 * seg.size
    return False


def _ink_gap(seg: Segment, other: Segment) -> float:
    return max(other.ink_y0 - seg.ink_y1, seg.ink_y0 - other.ink_y1, 0.0)


def _may_belong(seg: Segment, other: Segment, segments: list[Segment]) -> bool:
    """Does the fragment ``other`` (limit, index, numerator...) plausibly belong to ``seg``'s expression?

    A fraction piece belongs to the row its bar crosses (handled by ``_same_row_fraction_part``). Any other
    fragment belongs to the nearest full text segment it hangs under or over; a tie still counts as belonging
    to ``seg`` (uncertainty is only withdrawn when another expression is clearly closer).
    """
    if other.fraction_bars:
        return False
    best: tuple[float, Segment] | None = None
    for cand in segments:
        if cand is other or (len(_ink_text(cand)) <= 3 and cand.size <= 1.2 * other.size):
            continue
        if cand.ink_x1 < other.ink_x0 - 0.3 * cand.size or cand.ink_x0 > other.ink_x1 + 0.3 * cand.size:
            continue
        g = _ink_gap(cand, other)
        if best is None or g < best[0]:
            best = (g, cand)
    if best is None or best[1] is seg:
        return True
    return _ink_gap(seg, other) <= best[0] + 0.1 * seg.size


def _adjacent(seg: Segment, other: Segment, segments: list[Segment], other_reasons: set[str]) -> bool:
    """``other`` touches ``seg`` *and* may belong to its expression.

    Gaps are measured between glyph ink (cap height / baseline), not font boxes: boxes of consecutive lines
    overlap with tight leading although nothing touches. Ordinary text lines therefore stay independent, and
    fragments owned by a nearer expression do not make ``seg`` uncertain.
    """
    if _same_row_fraction_part(seg, other):
        return True
    if other.ink_x1 < seg.ink_x0 - 0.3 * seg.size or other.ink_x0 > seg.ink_x1 + 0.3 * seg.size:
        return False
    if other_reasons and other_reasons <= OWNERSHIP_SENSITIVE and not _may_belong(seg, other, segments):
        return False
    gap = _ink_gap(seg, other)
    # script/accent-like neighbours (clearly smaller glyphs, or a very short run such as a lone arrow or bar
    # glyph) float up to ~0.6 em away from what they belong to. A long full-size neighbour is a different text
    # line: it only matters when the ink genuinely overlaps.
    ref = seg.text_size
    accent_like = other.size < 0.82 * ref or len(_ink_text(other)) <= 3
    if gap <= (0.6 if accent_like else 0.0) * ref:
        return True
    # an arrow/accent/bracket glyph (private font or structural) clustered into the neighbouring line
    for e in other.elements:
        sp = e.span
        overline_glyphs = bool(sp.text.strip()) and set(sp.text.strip()) <= OVERLINE_GLYPHS
        if not (sp.is_private or overline_glyphs or any(c in STRUCTURAL for c in sp.text)):
            continue
        if sp.ink_x1 < seg.ink_x0 - 0.3 * seg.size or sp.ink_x0 > seg.ink_x1 + 0.3 * seg.size:
            continue
        span_gap = max(sp.y0 - seg.ink_y1, seg.ink_y0 - sp.y1, 0.0)
        if span_gap <= (0.6 if sp.size < 0.82 * seg.size else 0.15) * seg.size:
            return True
    return False


def items_from_segments(segments: list[Segment], page_number: int) -> list[MathItem]:
    """Build items, then downgrade any reliable item that has a non-reliable neighbour.

    A neighbour that is not reliable (orphan script, private glyph, overline, fraction part,
    incomplete integral...) sitting on or right next to a segment may belong to its formula,
    so that segment is not trustworthy either. Prefer flagging over an incomplete formula.
    """
    pairs = [(seg, segment_to_item(seg, page_number)) for seg in segments]
    # a neighbour that is uncertain only because a stroke happens to run next to it ("bar_adjacent") is a
    # soft signal about itself: it must not make further neighbours uncertain (no second-order propagation)
    flagged = [
        seg for seg, it in pairs
        if it is not None and it.status is not ItemStatus.RELIABLE and set(it.reasons) != {"bar_adjacent"}
    ]
    reasons_of = {id(seg): set(it.reasons) for seg, it in pairs if it is not None}
    all_segments = [seg for seg, _ in pairs]
    out: list[MathItem] = []
    for seg, item in pairs:
        if item is None:
            continue
        if any(_adjacent(seg, other, all_segments, reasons_of[id(other)]) for other in flagged if other is not seg):
            item = replace(
                item,
                status=item.status if item.status is not ItemStatus.RELIABLE else ItemStatus.UNCERTAIN,
                latex=None,
                latex_valid=None,
                validation_errors=(),
                evidence=(),
                reasons=tuple(sorted(set(item.reasons) | {"adjacent_uncertain"})),
            )
        out.append(item)
    return out


# --------------------------------------------------------------------------- rendering
def _join(parts: list[tuple[str, float, float]], size: float) -> str:
    out = ""
    prev_x1: float | None = None
    for text, x0, x1 in parts:
        if prev_x1 is not None and x0 - prev_x1 > 0.12 * size and not out.endswith(" ") and not text.startswith(" "):
            out += " "
        out += text
        prev_x1 = x1
    return out


def _span_text(sp: Span, ranges: list[tuple[int, int]], conv) -> tuple[str, list[str]]:
    """Convert a span glyph by glyph; glyph ranges under an overline are wrapped in ``\\overline{..}``."""
    starts = {r[0] for r in ranges}
    ends = {r[1] for r in ranges}
    problems: list[str] = []
    pieces: list[str] = []
    k = 0
    for ch in sp.text.strip():
        if ch.isspace():
            pieces.append(" ")
            continue
        if k in starts:
            pieces.append(r"\overline{")
        text, bad = conv(ch)
        problems.extend(bad)
        pieces.append(text)
        k += 1
        if k in ends:
            pieces.append("}")
    return "".join(pieces), problems


def _render(seg: Segment, convert) -> tuple[str, list[str]]:
    """Join glyph runs in reading order (by ink); every script follows its own base as _{..}^{..}."""
    problems: list[str] = []
    ranges: dict[int, list[tuple[int, int]]] = {}
    for sp, i0, i1 in seg.overlines:
        ranges.setdefault(id(sp), []).append((i0, i1))
    base_ids = {id(e.span) for e in seg.elements if e.script is None}
    scripts_of: dict[int, list[Element]] = {}
    loose: list[Element] = []
    for e in seg.elements:
        if e.script:
            if e.base is not None and id(e.base) in base_ids:
                scripts_of.setdefault(id(e.base), []).append(e)
            else:
                loose.append(e)

    def script_text(items: list[Element], kind: str) -> str:
        text = ""
        for s in sorted((i for i in items if i.script == kind), key=lambda i: i.span.ink_x0):
            t, bad = convert(s.span, ranges.get(id(s.span), []))
            problems.extend(bad)
            text += t
        return text

    out = ""
    prev_x1: float | None = None
    pending = {"sub": "", "sup": ""}

    def flush() -> None:
        nonlocal out
        if pending["sub"]:
            out += "_{" + pending["sub"] + "}"
        if pending["sup"]:
            out += "^{" + pending["sup"] + "}"
        pending["sub"] = pending["sup"] = ""

    units = [(e.span.ink_x0, 0, e) for e in seg.elements if e.script is None]
    units += [(e.span.ink_x0, 1, e) for e in loose]
    for _, is_loose, e in sorted(units, key=lambda u: (u[0], u[1])):
        text, bad = convert(e.span, ranges.get(id(e.span), []))
        problems.extend(bad)
        if is_loose:
            pending[e.script] += text
            prev_x1 = e.span.ink_x1
            continue
        flush()
        if prev_x1 is not None and e.span.ink_x0 - prev_x1 > 0.12 * seg.size and not out.endswith(" "):
            out += " "
        out += text
        end = e.span.ink_x1
        mine = scripts_of.get(id(e.span), [])
        sub, sup = script_text(mine, "sub"), script_text(mine, "sup")
        if sub:
            out += "_{" + sub + "}"
        if sup:
            out += "^{" + sup + "}"
        end = max([end] + [s.span.ink_x1 for s in mine])
        prev_x1 = end
    flush()
    return re.sub(r"\s+", " ", out).strip(), problems


def _text_conv(sp: Span, ranges: list[tuple[int, int]]) -> tuple[str, list[str]]:
    if sp.is_private:
        return UNKNOWN_MARK, []
    return _span_text(sp, ranges, lambda ch: (ch, []))


def _latex_conv(sp: Span, ranges: list[tuple[int, int]]) -> tuple[str, list[str]]:
    return _span_text(sp, ranges, _to_latex_text)


def segment_text(seg: Segment) -> str:
    """Readable text with scripts shown as _{..}/^{..} and private-font glyphs masked (as read, not normalized)."""
    text, _ = _render(seg, _text_conv)
    return text


# --------------------------------------------------------------------------- ln / In
_IN_ANY = re.compile(
    r"(?<![A-Za-zÀ-ÿ])In(?![A-Za-zÀ-ÿ])|(?<![A-Za-zÀ-ÿ])In(?=[a-z](?![A-Za-zÀ-ÿ]))"
)
_IN_ARGUMENT = re.compile(r"\s*(\(|\d|\^|[a-z](?![A-Za-zÀ-ÿ]))")
_RELATION = re.compile(r"[=<>≤≥⇔⇒]")


def normalize_ln(text: str) -> tuple[str, tuple[str, ...], bool]:
    """Read a capital-I + n token as the logarithm ``ln`` only with strong contextual evidence.

    In Arial, capital I and lowercase l are the same glyph, so geometry cannot decide. Evidence required for
    each occurrence: a relation sign (=, <, >, ...) in the same expression AND a mathematical argument right
    after the token (parenthesis, digit, exponent or a single variable letter). ``In`` is not a French word.
    Every occurrence without that evidence stays as read and makes the item uncertain (ambiguous=True).
    Returns (text, normalizations, ambiguous); the caller keeps the text as read.
    """
    if "In" not in text:
        return text, (), False
    context = bool(_RELATION.search(text))
    out: list[str] = []
    norms: list[str] = []
    last = 0
    ambiguous = False
    for m in _IN_ANY.finditer(text):
        if context and _IN_ARGUMENT.match(text[m.end():]):
            out.append(text[last:m.start()])
            out.append("ln")
            last = m.end()
            norms.append(f"In->ln@{m.start()}")
        else:
            ambiguous = True
    out.append(text[last:])
    return "".join(out), tuple(norms), ambiguous


def segment_latex(seg: Segment) -> tuple[str | None, list[str]]:
    """Convert a trusted segment to LaTeX, or return (None, reasons) when unsure."""
    out, problems = _render(seg, _latex_conv)
    if problems:
        return None, sorted(set(problems))
    out, _, ambiguous = normalize_ln(out)
    if ambiguous:
        return None, ["ln_in_ambiguous"]
    return FUNCTION_NAMES.sub(lambda m: "\\" + m.group(1), out), []


def _to_latex_text(text: str) -> tuple[str, list[str]]:
    out: list[str] = []
    bad: list[str] = []
    for ch in text:
        if ch in LATEX_SYMBOLS:
            out.append(LATEX_SYMBOLS[ch])
        elif ch in ASCII_ESCAPES:
            out.append(ASCII_ESCAPES[ch])
        elif ord(ch) < 128 and ch not in "\\^~":
            out.append(ch)
        elif ch.isalpha() and ord(ch) < 0x250:  # Latin letters with accents
            out.append(ch)
        else:
            bad.append(f"unmapped_symbol:U+{ord(ch):04X}")
    return "".join(out), bad


# --------------------------------------------------------------------------- item classification
def _math_signal(seg: Segment, text: str) -> bool:
    if any(e.script for e in seg.elements) or seg.reasons:
        return True
    if any(c in MATH_CHARS for c in text):
        return True
    return bool(re.search(r"[=<>]", text)) and bool(re.search(r"\d|\b[A-Za-z]\b", text))


def _prose_words(text: str) -> list[str]:
    cleaned = text.replace(UNKNOWN_MARK, " ")
    words = [w for w in PROSE_WORD_RE.findall(cleaned) if w.lower() not in MATH_WORDS]
    words += [w for w in re.findall(r"[A-Za-zÀ-ÿ]{2}", cleaned) if w.lower() in FRENCH_SHORT]
    return words


def _integrity_reasons(seg: Segment, text: str, formula_like: bool) -> set[str]:
    """Signals that part of an expression is missing or ambiguous in the text layer."""
    reasons: set[str] = set()
    t = text.replace(UNKNOWN_MARK, "").strip()
    tail = t.rstrip(" .,;:")
    if tail and (tail[-1] in "=+×·∈≤≥≠→↦⇔⇒<>∀∃−" or re.search(r"(?<![A-Za-zÀ-ÿ])-$", tail)):
        reasons.add("dangling_operator")
    if t and t[0] in "=≤≥≠∈→↦⇔⇒×·":
        reasons.add("dangling_operator")
    if re.search(r"[=≤≥≠]\s*[=≤≥≠]", t):
        reasons.add("double_operator")
    if re.search(r"(?<![A-Za-z])lim(?![A-Za-z])", t):
        reasons.add("stacked_limit")
    if re.search(r"([_^])\{[^{}]*\}\1\{", t) or re.search(r"([_^])\{[^{}]*\}[_^]\{[^{}]*\}\1\{", t):
        reasons.add("ambiguous_script_sequence")
    if re.search(r"[∀∃∈∉⊂⊃≤≥=<>]\s*[∈∉⊂⊃≤≥]", t):
        reasons.add("double_operator")
    if re.search(r"∫(_\{[^{}]*\})?(\^\{[^{}]*\})?\s*(d[a-zA-Z]\b|[;,.:]|$)", t):
        reasons.add("missing_integrand")
    for m in re.finditer(r"∫(_\{[^{}]*\})?(\^\{[^{}]*\})?", t):
        if (m.group(1) is None) != (m.group(2) is None):
            reasons.add("incomplete_limits")  # a definite integral needs both bounds
    body = re.sub(r"^\s*\w{1,2}\)\s*", "", t)  # drop list markers such as "2)"
    if re.search(r"(?<![A-Za-zÀ-ÿ])[A-Za-z]\s+\d|[}\)]\s+\d", body):
        reasons.add("missing_operator")  # e.g. "x^{2} 4 x": the sign between the terms is not in the text layer
    for op in re.finditer(r"[∑∏]", t):
        if not re.match(r"[∑∏]\s*_\{[^{}]+\}\^\{[^{}]+\}", t[op.start():]):
            reasons.add("incomplete_limits")
    if formula_like:
        body = re.sub(r"^\s*\w{1,2}\)\s*", "", t)
        if body.count("(") != body.count(")"):
            reasons.add("unbalanced_parentheses")
    return reasons


def _status_for(reasons: set[str]) -> ItemStatus:
    if not reasons:
        return ItemStatus.RELIABLE
    if any(r.split(":")[0] in VISION_REASONS for r in reasons):
        return ItemStatus.REQUIRES_VISION
    return ItemStatus.UNCERTAIN


def segment_to_item(seg: Segment, page_number: int) -> MathItem | None:
    raw = segment_text(seg)
    if not _math_signal(seg, raw):
        return None
    text, normalizations, ln_ambiguous = normalize_ln(raw)
    prose = _prose_words(text)
    reasons = set(seg.reasons) | seg.soft_reasons
    if ln_ambiguous:
        reasons.add("ln_in_ambiguous")
    reasons |= _integrity_reasons(seg, text, formula_like=not prose)
    plain = re.sub(r"[\^_{}]", "", text)
    if prose:
        kind = "mixed"
    elif len(plain) <= 25 and ("fraction_bar" in reasons or "orphan_script" in reasons):
        kind = "fragment"
    else:
        kind = "formula"
    has_signal_only_in_prose = (
        kind == "mixed" and not reasons and not any(e.script for e in seg.elements)
        and not any(c in MATH_CHARS for c in text) and not seg.overlines
    )
    if has_signal_only_in_prose:
        return None  # ordinary sentence containing "=" – not worth an item
    latex: str | None = None
    latex_valid: bool | None = None
    errors: tuple[str, ...] = ()
    if kind == "formula" and not reasons:
        latex, bad = segment_latex(seg)
        if bad:
            reasons.update(bad)
        elif latex is not None:
            result = validate_latex(latex)
            latex_valid = result.valid
            errors = result.errors
            if not result.valid:
                reasons.add("latex_invalid")
                latex = None
    status = _status_for(reasons)
    if status is ItemStatus.RELIABLE and kind == "formula" and latex is None:
        status = ItemStatus.UNCERTAIN
        reasons.add("no_latex")
    evidence: tuple[str, ...] = ()
    if status is ItemStatus.RELIABLE:
        found = ["glyph_order_by_ink", "no_foreign_glyph_inside", "no_unresolved_bar_or_graphic"]
        if any(e.script for e in seg.elements):
            found.append("scripts_attached_to_left_glyph")
        if re.search(r"[∫∑∏]", text):
            found.append("operator_limits_grouped")
        if seg.overlines:
            found.append("overline_resolved_from_glyph_extents")
        if normalizations:
            found.append("ln_context_evidence")
        if latex_valid:
            found.append("latex_valid")
        evidence = tuple(found)
    bbox = (round(seg.x0, 1), round(seg.y0, 1), round(seg.x1, 1), round(seg.y1, 1))
    return MathItem(
        page_number=page_number,
        kind=kind,
        text=text,
        latex=latex,
        source="native",
        status=status,
        reasons=tuple(sorted(reasons)),
        bbox=bbox,
        latex_valid=latex_valid,
        validation_errors=errors,
        raw_text=raw if normalizations else None,
        normalizations=normalizations,
        evidence=evidence,
    )


# --------------------------------------------------------------------------- page access
def page_spans(page) -> list[Span]:
    """Page spans rebuilt at glyph level: a PDF span is split wherever glyphs of another span are
    interleaved inside it (PDF writers batch same-font glyphs into one run regardless of position)."""
    raw: list[tuple[dict, list[dict]]] = []
    for block in page.get_text("rawdict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for sp in line.get("spans", []):
                chars = sp.get("chars", [])
                if chars:
                    raw.append((sp, chars))
    ink: list[tuple[float, float, float, int]] = []
    for ri, (_, chars) in enumerate(raw):
        for c in chars:
            if c["c"].strip():
                b = c["bbox"]
                ink.append(((b[0] + b[2]) / 2, b[1], b[3], ri))
    ink.sort()
    xs = [t[0] for t in ink]

    spans: list[Span] = []
    for ri, (sp, chars) in enumerate(raw):
        sx0, sy0, sx1, sy1 = sp["bbox"]
        ink_idx = [i for i, c in enumerate(chars) if c["c"].strip()]
        cut_after: set[int] = set()
        for a, b in zip(ink_idx, ink_idx[1:]):
            ab, bb = chars[a]["bbox"], chars[b]["bbox"]
            lo = bisect_right(xs, (ab[0] + ab[2]) / 2)
            hi = bisect_left(xs, (bb[0] + bb[2]) / 2)
            for t in ink[lo:hi]:
                if t[3] == ri:
                    continue
                if min(t[2], sy1) - max(t[1], sy0) >= 0.3 * min(t[2] - t[1], sy1 - sy0):
                    cut_after.add(a)
                    break
        runs: list[tuple[int, int]] = []
        start = 0
        for i in range(len(chars)):
            if i in cut_after:
                runs.append((start, i + 1))
                start = i + 1
        runs.append((start, len(chars)))
        whole = len(runs) == 1
        for start, end in runs:
            part = chars[start:end]
            glyphs = tuple((c["c"], c["bbox"][0], c["bbox"][2]) for c in part if c["c"].strip())
            if not glyphs:
                continue
            spans.append(
                Span(
                    "".join(c["c"] for c in part), sp["font"], float(sp["size"]),
                    sx0 if whole else part[0]["bbox"][0], sy0, sx1 if whole else part[-1]["bbox"][2], sy1,
                    float(sp["origin"][1]), glyphs[0][1], glyphs[-1][2], glyphs,
                )
            )
    return spans


def page_bars(page) -> list[tuple[float, float, float]]:
    """Thin horizontal strokes/rectangles: candidate fraction bars (also table rules)."""
    bars: list[tuple[float, float, float]] = []
    for d in page.get_drawings():
        r = d["rect"]
        if r.height <= 1.5 and r.width >= 3 and len(d.get("items", [])) <= 2:
            bars.append((r.x0, r.x1, (r.y0 + r.y1) / 2))
    return bars


def page_graphics(page) -> list[tuple[float, float, float, float]]:
    """Small non-thin drawings (radicals, braces, arrows...). Large boxes/backgrounds are ignored."""
    out: list[tuple[float, float, float, float]] = []
    for d in page.get_drawings():
        r = d["rect"]
        thin = r.height <= 1.5 and r.width >= 3
        if not thin and r.width <= 150 and r.height <= 60 and (r.width > 1 or r.height > 1):
            out.append((r.x0, r.y0, r.x1, r.y1))
    return out


class NativeExtractor(FormulaExtractor):
    name = "native"

    def extract_pages(self, pdf_path: Path, pages: Iterable[int]) -> Iterator[PageExtraction]:
        pdf_path = Path(pdf_path)
        try:
            doc = fitz.open(pdf_path)
        except Exception as error:  # FileNotFoundError, FileDataError, ...
            raise ExtractionError(f"Cannot open PDF '{pdf_path}': {error}") from error
        with doc:
            for number in pages:
                if not 1 <= number <= len(doc):
                    raise ExtractionError(f"Page {number} is out of range (1-{len(doc)})")
                yield self._extract(doc, number, pdf_path.name)

    def _extract(self, doc, number: int, filename: str) -> PageExtraction:
        page = doc[number - 1]
        original = clean_text(page.get_text("text"))
        try:
            spans = page_spans(page)
            bars = page_bars(page)
            segments = build_segments(spans, bars, page_graphics(page))
        except Exception as error:  # never crash a whole run on one bad page
            return PageExtraction(
                number, filename, self.name, PageStatus.NEEDS_VISION, original, "",
                reasons=[f"native_error:{type(error).__name__}"],
            )
        n_images = len(page.get_images(full=True))
        reasons: list[str] = []
        if not spans and not original:
            if n_images or page.get_drawings():
                return PageExtraction(
                    number, filename, self.name, PageStatus.NEEDS_VISION, original, "",
                    reasons=["no_text_layer", f"images:{n_images}"],
                )
            return PageExtraction(number, filename, self.name, PageStatus.CLEAN, original, "", reasons=["empty_page"])
        items = items_from_segments(segments, number)
        text = "\n".join(segment_text(s) for s in segments)
        flagged = [it for it in items if it.status is not ItemStatus.RELIABLE]
        for it in flagged:
            reasons.extend(r.split(":")[0] if r.startswith(("unmapped_symbol", "native_error")) else r for r in it.reasons)
        if flagged:
            status = PageStatus.NEEDS_VISION
        elif items:
            status = PageStatus.NATIVE_OK
        else:
            status = PageStatus.CLEAN
        info = [f"images:{n_images}"] if n_images else []
        return PageExtraction(
            number, filename, self.name, status, original, text, items,
            reasons=sorted(set(reasons)) + info,
            usage={"spans": len(spans), "bars": len(bars)},
            vision_regions=[it.bbox for it in flagged if it.bbox],
        )
