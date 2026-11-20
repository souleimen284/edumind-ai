from pathlib import Path

import pymupdf as fitz
import pytest

from edumind.ingestion.text_cleaner import clean_text
from edumind.math.models import ExtractionError, ItemStatus, PageStatus
from edumind.math.native_extractor import (
    UNKNOWN_MARK,
    NativeExtractor,
    Span,
    build_segments,
    items_from_segments,
)


def make_pdf(path: Path, draw) -> Path:
    doc = fitz.open()
    page = doc.new_page()
    draw(page)
    doc.save(path)
    doc.close()
    return path


def span(text, x0, baseline, size=10.0, font="Helvetica", width=None):
    width = width if width is not None else 5.0 * len(text)
    return Span(text, font, size, x0, baseline - size * 0.8, x0 + width, baseline + size * 0.2, baseline)


def items_for(spans, bars=None):
    return items_from_segments(build_segments(spans, bars), 1)


def items_for_graphics(spans, graphics):
    return items_from_segments(build_segments(spans, None, graphics), 1)


# ---------- real PDFs generated on the fly ----------

def test_prose_page_is_clean_and_original_text_matches_pdfloader(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", lambda p: p.insert_text((72, 100), "Bonjour les eleves, voici une phrase simple.", fontsize=11))
    result = NativeExtractor().extract_page(pdf, 1)
    assert result.status is PageStatus.CLEAN
    with fitz.open(pdf) as doc:
        assert result.original_text == clean_text(doc[0].get_text("text"))
    assert result.items == []


def test_formula_with_superscript_is_reconstructed_as_latex(tmp_path):
    def draw(page):
        page.insert_text((72, 100), "f(x) = x", fontsize=11)
        width = fitz.get_text_length("f(x) = x", fontname="helv", fontsize=11)
        page.insert_text((72 + width, 96), "2", fontsize=7)

    result = NativeExtractor().extract_page(make_pdf(tmp_path / "b.pdf", draw), 1)
    assert result.status is PageStatus.NATIVE_OK
    [item] = result.items
    assert item.kind == "formula" and item.status is ItemStatus.RELIABLE
    assert item.latex == "f(x) = x^{2}"
    assert item.latex_valid is True and item.source == "native"


def test_dangling_operator_is_flagged_not_completed(tmp_path):
    pdf = make_pdf(tmp_path / "c.pdf", lambda p: p.insert_text((72, 100), "f(x) =", fontsize=11))
    result = NativeExtractor().extract_page(pdf, 1)
    assert result.status is PageStatus.NEEDS_VISION
    [item] = result.items
    assert item.status is ItemStatus.UNCERTAIN and item.latex is None
    assert "dangling_operator" in item.reasons


def test_image_only_page_needs_vision(tmp_path):
    def draw(page):
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), False)
        pix.clear_with(180)
        page.insert_image(fitz.Rect(72, 72, 200, 200), pixmap=pix)

    result = NativeExtractor().extract_page(make_pdf(tmp_path / "d.pdf", draw), 1)
    assert result.status is PageStatus.NEEDS_VISION
    assert "no_text_layer" in result.reasons


def test_blank_page_is_clean(tmp_path):
    result = NativeExtractor().extract_page(make_pdf(tmp_path / "e.pdf", lambda p: None), 1)
    assert result.status is PageStatus.CLEAN and "empty_page" in result.reasons


def test_missing_pdf_and_bad_page_raise_clear_errors(tmp_path):
    with pytest.raises(ExtractionError, match="Cannot open PDF"):
        NativeExtractor().extract_page(tmp_path / "missing.pdf", 1)
    garbage = tmp_path / "garbage.pdf"
    garbage.write_bytes(b"not a pdf at all")
    with pytest.raises(ExtractionError):
        NativeExtractor().extract_page(garbage, 1)
    pdf = make_pdf(tmp_path / "f.pdf", lambda p: p.insert_text((72, 100), "x", fontsize=11))
    with pytest.raises(ExtractionError, match="out of range"):
        NativeExtractor().extract_page(pdf, 2)
    with pytest.raises(ExtractionError, match="out of range"):
        NativeExtractor().extract_page(pdf, 0)


# ---------- synthetic spans: cases that need fonts we cannot embed in a test ----------

def test_private_mathtype_font_is_masked_and_flagged():
    spans = [span("g(x) = ", 10, 100), span("ru alIoU", 45, 100, font="ABCDEF+MT-Extra")]
    [item] = items_for(spans)
    assert item.status is ItemStatus.REQUIRES_VISION and item.latex is None  # glyph identity is unknowable natively
    assert any(r.startswith("private_math_font") for r in item.reasons)
    assert UNKNOWN_MARK in item.text and "ru alIoU" not in item.text


def test_structural_bracket_glyphs_are_flagged():
    spans = [span("on a ", 10, 100), span("⎡⎣", 40, 100), span("u(x)", 50, 100), span("⎤⎦", 70, 100)]
    [item] = items_for(spans)
    assert item.status is ItemStatus.REQUIRES_VISION and "structural_glyph" in item.reasons


def test_unmapped_symbol_prevents_latex():
    [item] = items_for([span("x ⊕ y = z", 10, 100)])
    assert item.status is ItemStatus.UNCERTAIN and item.latex is None
    assert any(r.startswith("unmapped_symbol") for r in item.reasons)


def test_stacked_fraction_bar_flags_numerator_and_denominator():
    spans = [span("1", 100, 100, width=5), span("2", 100, 120, width=5)]
    items = items_for(spans, bars=[(96.0, 110.0, 108.0)])
    assert len(items) == 2
    assert all(it.status is ItemStatus.REQUIRES_VISION and "fraction_bar" in it.reasons for it in items)


def test_single_underline_is_not_a_fraction():
    items = items_for([span("2", 100, 100, width=5)], bars=[(96.0, 110.0, 108.0)])
    assert items == []


def test_script_attaches_to_adjacent_base_and_orphan_is_flagged():
    [item] = items_for([span("x", 10, 100, width=5), span("2", 15.5, 96, size=6, width=3)])
    assert item.text == "x^{2}" or item.text.endswith("x^{2}")
    orphans = items_for([span("b", 300, 60, size=6, width=3), span("hello world text here", 10, 100)])
    assert any("orphan_script" in it.reasons for it in orphans)


def test_blank_gap_means_missing_symbols():
    [item] = items_for([span("On note cette    valeur = 3", 10, 100)])
    assert "blank_gap" in item.reasons and item.status is ItemStatus.UNCERTAIN


def test_integral_bounds_are_merged_into_one_group():
    spans = [
        span("A = ", 10, 100), span("∫", 27, 100, width=6),
        span("-", 33.5, 106, size=6, width=3), span("0", 33.5, 94, size=6, width=3),
        span("π", 37, 106, size=6, width=3),
        span("cos 2x dx", 42, 100, width=45),
    ]
    [item] = items_for(spans)
    assert item.status is ItemStatus.RELIABLE and item.text == "A = ∫_{-π}^{0} cos 2x dx"
    assert item.latex == r"A = \int _{-\pi }^{0} \cos 2x dx" and item.latex_valid


def test_sum_limits_stacked_around_big_operator_are_attached():
    spans = [
        span("E(X) =", 10, 100, size=12, width=36),
        span("∑", 50, 100, size=18, width=12, font="Symbol"),
        span("i=1", 52, 112, size=6.5, width=9),
        span("5", 55, 88, size=6.5, width=4),
        span("x p(X)", 64, 100, size=12, width=30),
    ]
    items = items_for(spans)
    assert any(it.text.startswith("E(X) = ∑_{i=1}^{5}") and it.status is ItemStatus.RELIABLE for it in items)


def test_sum_without_both_limits_is_flagged():
    [item] = items_for([span("E(X) = ∑ x p(X)", 10, 100)])
    assert item.status is ItemStatus.UNCERTAIN and "incomplete_limits" in item.reasons


def test_small_inline_span_may_be_a_lost_subscript():
    spans = [span("p(X = x", 10, 100, size=12, width=40), span("i", 50, 100, size=6.5, width=3), span(") = 1", 54, 100, size=12, width=25)]
    [item] = items_for(spans)
    assert item.status is ItemStatus.UNCERTAIN and "small_inline_span" in item.reasons


def test_vector_graphic_over_math_flags_it_but_not_plain_prose():
    math = [span("s(X) = V(X)", 10, 100, width=60)]
    [item] = items_for_graphics(math, [(24.0, 90.0, 70.0, 105.0)])
    assert item.status is ItemStatus.REQUIRES_VISION and "vector_graphic" in item.reasons
    assert items_for_graphics([span("Bonjour tout le monde ici", 10, 100, width=120)], [(24.0, 90.0, 70.0, 105.0)]) == []


def test_plain_sentence_with_equals_is_not_an_item():
    assert items_for([span("Le point A est tel que l'abscisse vaut x = 2 sur la figure", 10, 100)]) == []
