"""Native (offline, free) math extraction from the PDF text layer.

Principles
- Never guess. A segment is only turned into LaTeX when every glyph was read from
  a trustworthy font, scripts are attached to an adjacent base, no stacked
  structure (fraction bars, big brackets, radicals) is involved, and the result
  passes LaTeX validation. Everything else is kept as-is, marked uncertain, and
  the page is flagged ``needs_vision``.
- Glyphs from MathType/TeX private-encoding fonts are decoded to wrong ASCII by
  PDF text extraction, so they are replaced by an explicit marker (never kept).
- ``original_text`` is exactly what the existing PDFLoader would produce so the
  old and new pipelines can be compared.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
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
MATH_CHARS = set("∫∑∏∞≤≥≠≈∈∉⊂⊃⊆⊇∪∩∀∃→↦⇒⇔±×÷∂∆∇−·∅") | set(
    "αβγδεζηθικλμνξπρσςτυφχψωΓΔΘΛΞΠΣΦΨΩℝℕℤℚℂ"
)
PRIVATE_USE_RE = re.compile(r"[-�]")
PROSE_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]{3,}")
MATH_WORDS = {"sin", "cos", "tan", "cot", "log", "exp", "lim", "max", "min", "sup", "inf", "det", "dim", "ker", "deg", "mod", "arg", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh"}
FRENCH_SHORT = {"et", "ou", "de", "du", "si", "un", "une", "le", "la", "les", "en", "au", "ni", "où", "par", "sur", "que", "pour", "dans", "avec", "est", "sont", "tel", "telle"}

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

    @property
    def font_name(self) -> str:
        return self.font.split("+")[-1]

    @property
    def is_private(self) -> bool:
        return bool(PRIVATE_FONT_RE.match(self.font_name))


@dataclass
class Element:
    span: Span
    script: str | None = None  # None (base) | "sup" | "sub"
    small_inline: bool = False  # short small-font span left on the baseline (could be a lost script)


@dataclass
class Segment:
    elements: list[Element]
    orphan: bool = False
    reasons: set[str] = field(default_factory=set)
    soft_reasons: set[str] = field(default_factory=set)  # only matter if the segment is mathematical

    @property
    def x0(self) -> float:
        return min(e.span.x0 for e in self.elements)

    @property
    def x1(self) -> float:
        return max(e.span.x1 for e in self.elements)

    @property
    def y0(self) -> float:
        return min(e.span.y0 for e in self.elements)

    @property
    def y1(self) -> float:
        return max(e.span.y1 for e in self.elements)

    @property
    def baseline(self) -> float:
        bases = [e.span for e in self.elements if e.script is None] or [e.span for e in self.elements]
        return statistics.mean(s.baseline for s in bases)

    @property
    def size(self) -> float:
        bases = [e.span.size for e in self.elements if e.script is None] or [e.span.size for e in self.elements]
        return max(bases)


def _weighted_body_size(spans: list[Span]) -> float:
    sizes: list[float] = []
    for s in spans:
        sizes.extend([round(s.size, 1)] * max(len(s.text.strip()), 1))
    return statistics.median(sizes)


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
    small = [s for s in spans if s.size < 0.82 * body]
    bases = [s for s in spans if s.size >= 0.82 * body]

    rows: list[list[Element]] = []
    for s in sorted(bases, key=lambda t: (t.baseline, t.x0)):
        for row in rows:
            ref = statistics.mean(e.span.baseline for e in row)
            if abs(s.baseline - ref) <= 0.4 * body:
                row.append(Element(s))
                break
        else:
            rows.append([Element(s)])

    orphans: list[Span] = []
    for sc in sorted(small, key=lambda t: (t.baseline, t.x0)):
        best: tuple[float, list[Element], str] | None = None
        same_baseline_row: list[Element] | None = None
        for row in rows:
            for e in row:
                b = e.span
                dy = sc.baseline - b.baseline
                gap = sc.x0 - b.x1
                if abs(dy) < 0.2 * b.size and -2.0 <= gap <= 3.0 * b.size:
                    same_baseline_row = row
                if 0.2 * b.size <= abs(dy) <= 0.95 * b.size and -0.3 * b.size <= gap <= 0.6 * b.size:
                    dist = abs(gap) + abs(dy)
                    if best is None or dist < best[0]:
                        best = (dist, row, "sup" if dy < 0 else "sub")
                elif (
                    b.text.strip() in ("∑", "∏")
                    and b.x0 - 3 <= (sc.x0 + sc.x1) / 2 <= b.x1 + 3
                    and 0.25 * b.size <= abs(dy) <= 1.6 * b.size
                ):  # limits stacked above/below a big operator
                    dist = abs(dy) / 10
                    if best is None or dist < best[0]:
                        best = (dist, row, "sup" if dy < 0 else "sub")
        if best is not None:
            best[1].append(Element(sc, best[2]))
        elif same_baseline_row is not None:
            same_baseline_row.append(Element(sc, small_inline=len(sc.text.strip()) <= 3))
        else:
            orphans.append(sc)

    segments: list[Segment] = []
    for row in rows:
        ordered = sorted(row, key=lambda e: (e.span.x0, e.script is not None))
        current: list[Element] = []
        for el in ordered:
            if current:
                gap = el.span.x0 - max(e.span.x1 for e in current)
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

    for seg in segments:
        _annotate(seg)
    _mark_fractions(segments, bars or [])
    _mark_graphics(segments, bars or [], graphics or [])
    segments.sort(key=lambda g: (round(g.baseline / (0.5 * body)), g.x0))
    return segments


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
    if any(re.search(r" {3,}", e.span.text) for e in seg.elements):
        seg.reasons.add("blank_gap")
    if any(e.small_inline for e in seg.elements):
        seg.soft_reasons.add("small_inline_span")


def _mark_graphics(
    segments: list[Segment],
    bars: list[tuple[float, float, float]],
    graphics: list[tuple[float, float, float, float]],
) -> None:
    """Vector drawings touching a segment may hide radicals, overlines, arrows or braces."""
    for seg in segments:
        for gx0, gy0, gx1, gy1 in graphics:
            if gx0 <= seg.x1 + 2 and gx1 >= seg.x0 - 2 and gy0 <= seg.y1 + 2 and gy1 >= seg.y0 - 2:
                seg.soft_reasons.add("vector_graphic")
                break
        for bx0, bx1, by in bars:
            overlap = min(bx1, seg.x1) - max(bx0, seg.x0)
            if overlap >= 0.5 * min(bx1 - bx0, seg.x1 - seg.x0) and (
                -1.0 <= seg.y0 - by <= 0.5 * seg.size or -1.0 <= by - seg.y1 <= 0.5 * seg.size
            ):
                seg.soft_reasons.add("bar_adjacent")
                break


def _mark_fractions(segments: list[Segment], bars: list[tuple[float, float, float]]) -> None:
    """A stacked fraction = a thin bar with short text directly above AND below it."""
    for bx0, bx1, by in bars:
        above: list[Segment] = []
        below: list[Segment] = []
        for seg in segments:
            if sum(len(e.span.text.strip()) for e in seg.elements) > 25:
                continue
            overlap = min(bx1, seg.x1) - max(bx0, seg.x0)
            if overlap < 0.5 * min(bx1 - bx0, seg.x1 - seg.x0):
                continue
            lim = 0.8 * seg.size
            if -1.0 <= by - seg.y1 <= lim:  # segment sits above the bar
                above.append(seg)
            elif -1.0 <= seg.y0 - by <= lim:  # segment sits below the bar
                below.append(seg)
        if above and below:
            for seg in above + below:
                seg.reasons.add("fraction_bar")


def _join(parts: list[tuple[str, float, float]], size: float) -> str:
    out = ""
    prev_x1: float | None = None
    for text, x0, x1 in parts:
        if prev_x1 is not None and x0 - prev_x1 > 0.12 * size and not out.endswith(" ") and not text.startswith(" "):
            out += " "
        out += text
        prev_x1 = x1
    return out


def _render(seg: Segment, convert) -> tuple[str, list[str]]:
    """Join elements in reading order; consecutive scripts become one _{..}^{..} group."""
    problems: list[str] = []
    out = ""
    prev_x1: float | None = None
    run = {"sub": "", "sup": ""}

    def flush() -> None:
        nonlocal out
        if run["sub"]:
            out += "_{" + run["sub"] + "}"
        if run["sup"]:
            out += "^{" + run["sup"] + "}"
        run["sub"] = run["sup"] = ""

    for e in sorted(seg.elements, key=lambda e: (e.span.x0, e.script is not None)):
        text, bad = convert(e.span)
        problems.extend(bad)
        if e.script:
            run[e.script] += text
            prev_x1 = e.span.x1
            continue
        flush()
        if prev_x1 is not None and e.span.x0 - prev_x1 > 0.12 * seg.size and not out.endswith(" "):
            out += " "
        out += text
        prev_x1 = e.span.x1
    flush()
    return re.sub(r"\s+", " ", out).strip(), problems


def segment_text(seg: Segment) -> str:
    """Readable text with scripts shown as _{..}/^{..} and private-font glyphs masked."""
    text, _ = _render(seg, lambda sp: (UNKNOWN_MARK if sp.is_private else sp.text.strip(), []))
    return text


def segment_latex(seg: Segment) -> tuple[str | None, list[str]]:
    """Convert a trusted segment to LaTeX, or return (None, reasons) when unsure."""
    out, problems = _render(seg, lambda sp: _to_latex_text(sp.text.strip()))
    if problems:
        return None, sorted(set(problems))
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
    for op in re.finditer(r"[∑∏]", t):
        if not re.match(r"[∑∏]\s*_\{[^{}]+\}\^\{[^{}]+\}", t[op.start():]):
            reasons.add("incomplete_limits")
    if formula_like:
        body = re.sub(r"^\s*\w{1,2}\)\s*", "", t)
        if body.count("(") != body.count(")"):
            reasons.add("unbalanced_parentheses")
    return reasons


def segment_to_item(seg: Segment, page_number: int) -> MathItem | None:
    text = segment_text(seg)
    if not _math_signal(seg, text):
        return None
    prose = _prose_words(text)
    reasons = set(seg.reasons) | seg.soft_reasons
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
        and not any(c in MATH_CHARS for c in text)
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
    status = ItemStatus.UNCERTAIN if reasons else ItemStatus.RELIABLE
    if status is ItemStatus.RELIABLE and kind == "formula" and latex is None:
        status = ItemStatus.UNCERTAIN
        reasons.add("no_latex")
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
    )


def page_spans(page) -> list[Span]:
    spans: list[Span] = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for sp in line.get("spans", []):
                x0, y0, x1, y1 = sp["bbox"]
                spans.append(Span(sp["text"], sp["font"], float(sp["size"]), x0, y0, x1, y1, float(sp["origin"][1])))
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
        items = [it for it in (segment_to_item(s, number) for s in segments) if it is not None]
        text = "\n".join(segment_text(s) for s in segments)
        uncertain = [it for it in items if it.status is ItemStatus.UNCERTAIN]
        for it in uncertain:
            reasons.extend(r.split(":")[0] if r.startswith(("unmapped_symbol", "native_error")) else r for r in it.reasons)
        if uncertain:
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
        )
