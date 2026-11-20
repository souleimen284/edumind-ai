"""Regression tests for ink-extent adjacency, fragment ownership and the end of second-order propagation.

Synthetic cases use real span geometry (12 pt Arial, font box -0.77/+0.23 em around the baseline). Real-page
cases are skipped when the sample book is absent.
"""

from pathlib import Path

import pytest

from edumind.math.models import ItemStatus
from edumind.math.native_extractor import (
    Element,
    NativeExtractor,
    Segment,
    Span,
    build_segments,
    items_from_segments,
)

PDF = Path(__file__).resolve().parents[1] / "data" / "sample_courses" / "math_bac technique_book.pdf"
needs_pdf = pytest.mark.skipif(not PDF.exists(), reason="sample PDF not available")
_pages: dict[int, object] = {}


def page(n):
    if n not in _pages:
        _pages[n] = NativeExtractor().extract_page(PDF, n)
    return _pages[n]


def line(n, text):
    return [it for it in page(n).items if it.text.strip() == text]


def one(n, text):
    found = line(n, text)
    assert len(found) == 1, (n, text, [it.text for it in page(n).items])
    return found[0]


def sp(text, x0, x1, base, size=12.0, font="ArialMT"):
    return Span(text, font, size, x0, base - 0.77 * size, x1, base + 0.23 * size, base, x0, x1)


# ---- 1. ink extents: tight leading is not adjacency ------------------------------------------
def test_tight_leading_does_not_make_a_clean_line_uncertain_next_to_a_flagged_one():
    # pitch 11.5 pt: the font boxes overlap by 0.5 pt, the glyph ink is 2 pt apart
    clean = sp("x = 2x + 1", 60.0, 150.0, 200.0)
    flagged = [sp("uv = wxz +", 60.0, 100.0, 211.5), sp("", 100.0, 112.0, 211.5, font="MT-Extra")]
    found = items_from_segments(build_segments([clean, *flagged]), 1)
    by_text = {it.text: it for it in found}
    assert by_text["x = 2x + 1"].status is ItemStatus.RELIABLE
    assert any(it.status is ItemStatus.REQUIRES_VISION for it in found)


def test_ink_that_really_overlaps_still_propagates():
    clean = sp("x = 2x + 1", 60.0, 150.0, 200.0)
    flagged = [sp("uv = wxz +", 60.0, 100.0, 203.0), sp("", 100.0, 112.0, 203.0, font="MT-Extra")]  # 3 pt pitch
    found = items_from_segments(build_segments([clean, *flagged]), 1)
    assert next(it for it in found if it.text.startswith("x = 2x")).status is not ItemStatus.RELIABLE


# ---- 3. no second-order propagation ------------------------------------------------------------
def _segment(text, x0, x1, base, soft=(), hard=()):
    seg = Segment([Element(sp(text, x0, x1, base))])
    seg.soft_reasons.update(soft)
    seg.reasons.update(hard)
    return seg


def test_neighbour_uncertain_only_because_of_a_nearby_bar_does_not_propagate():
    a = _segment("y = 3", 60.0, 100.0, 200.0)
    b = _segment("x = 2", 102.0, 142.0, 200.0, soft={"bar_adjacent"})
    found = {it.text: it for it in items_from_segments([a, b], 1)}
    assert found["x = 2"].status is not ItemStatus.RELIABLE
    assert found["y = 3"].status is ItemStatus.RELIABLE


def test_neighbour_with_a_hard_reason_still_propagates():
    a = _segment("y = 3", 60.0, 100.0, 200.0)
    b = _segment("x = 2", 102.0, 142.0, 200.0, hard={"missing_operator"})
    found = {it.text: it for it in items_from_segments([a, b], 1)}
    assert found["y = 3"].status is ItemStatus.UNCERTAIN and "adjacent_uncertain" in found["y = 3"].reasons


# ---- 2. fraction / limit ownership (real pages) ----------------------------------------------
@needs_pdf
@pytest.mark.parametrize(
    "n, text",
    [
        (36, "d) f(x) = 5, x_{0} = 3"),  # denominator of the previous line's fraction sits just above
        (186, "n = 5."),  # fraction dx/x belongs to the next line
        (242, "a) z^{2} = - 2 i"),  # numerator of b) on the next line
        (244, "b) iz^{2} - (1 - 5i) z + 6 i - 2 = 0"),
        (247, "a) Vérifier que z_{k} est une solution de ( E )."),
        (68, "C3 : courbe de f(x) = x^{3}"),  # the x of x->+oo under lim of the line above
        (254, "Montrer que OMM_{1}M_{2} est un losange."),
    ],
)
def test_real_line_next_to_another_lines_fraction_or_limit_stays_reliable(n, text):
    assert one(n, text).status is ItemStatus.RELIABLE


@needs_pdf
@pytest.mark.parametrize(
    "n, text",
    [
        (38, "si x ≠ x_{0}"),  # the fraction (f(x)-f(x0))/(x-x0) on the same row belongs to it
        (135, "sur l'intervalle [0,+∞[ telle"),
        (176, "∫_{a}^{b}f(x) dx ≤M ."),  # 1/(b-a) in front of the integral
        (233, "( z' ≠ 0)"),
        (55, "; a = 1"),  # continuation of (2x-3)/(x+4)
        (205, "< 0."),  # continuation of the fraction chain
        (322, "≈ 0,076."),
    ],
)
def test_real_continuation_of_a_fraction_on_its_row_stays_uncertain(n, text):
    item = [it for it in page(n).items if it.text.strip() == text][0]
    assert item.status is ItemStatus.UNCERTAIN and "adjacent_uncertain" in item.reasons


@needs_pdf
def test_real_p176_both_integrals_after_1_over_b_minus_a_stay_uncertain():
    hits = [it for it in page(176).items if it.text.strip() == "∫_{a}^{b}f(x) dx."]
    assert len(hits) == 2 and all(it.status is ItemStatus.UNCERTAIN for it in hits)


# ---- arrows / overline glyphs belonging to the line below stay first-order ---------------------
@needs_pdf
def test_real_p235_overline_typed_as_underscores_is_not_lost_silently():
    """z = - z-bar: the bar is a run of '_' glyphs that the text layer clustered into the line above."""
    item = [it for it in page(235).items if it.text.startswith("z est imaginaire pur")][0]
    assert item.status is not ItemStatus.RELIABLE


@needs_pdf
@pytest.mark.parametrize("n", [163, 164])
def test_real_p163_p164_arrow_lines_stay_uncertain(n):
    hits = [it for it in page(n).items if it.text.startswith("(O, i, j)")]
    assert hits and all(it.status is not ItemStatus.RELIABLE for it in hits)


# ---- real pages named in the review ----------------------------------------------------------
@needs_pdf
def test_real_p145_inverse_function_expression():
    item = one(145, "2) On note f^{-1}la fonction réciproque de f. Calculer f^{-1}(0) et f^{-1} (1).")
    assert item.status is ItemStatus.RELIABLE
    assert item.text.count("f^{-1}") == 3  # every exponent -1 is attached to its f


@needs_pdf
@pytest.mark.xfail(strict=True, reason="known defect: no space is emitted after a superscript ('f^{-1}la')")
def test_real_p145_space_after_superscript():
    assert any("f^{-1} la fonction" in it.text for it in page(145).items)


@needs_pdf
def test_real_p197_brackets_and_subscripts():
    for text in (
        "• (u_{n}) est croissante (resp. strictement croissante) sur K si et seulement",
        "• (u_{n}) est décroissante (resp. strictement décroissante) sur K si et",
        "• (u_{n}) est constante sur K si et seulement si ∀ n ∈ K, u_{n+1}= u_{n}.",
    ):
        item = one(197, text)
        assert item.status is ItemStatus.RELIABLE and "(u_{n})" in item.text


@needs_pdf
def test_real_p230_operator_order():
    assert one(230, "z_{1} = 1 + e^{iθ} ; z_{2} = 1 - e^{iθ}").status is ItemStatus.RELIABLE
    item = one(230, "z_{3} = (1 + i) (cos θ + i sin θ) ; z_{4} = sin θ + i(1 + cos θ)")
    assert item.status is ItemStatus.RELIABLE


# ---- borderline cases (kept reliable: complete as a line, the statement continues on another line) ----
@needs_pdf
def test_real_p136_lone_interval_line_and_p170_wrapped_equalities():
    assert one(136, "]1, +∞[").status is ItemStatus.RELIABLE
    assert one(170, "* ∫_{a}^{b}1 dt = b - a ; ∫_{a}^{b} x dt = x(b - a)").status is ItemStatus.RELIABLE


# ---- two-column layouts: a fraction in the other column on the same row makes the line uncertain ----
@needs_pdf
@pytest.mark.parametrize("n, text", [(94, "sur ]0, +∞[ ."), (168, "tions primitives de f sur l'intervalle ]-2,+∞[ .")])
def test_real_same_row_fraction_in_the_other_column_is_conservatively_uncertain(n, text):
    item = [it for it in page(n).items if it.text.strip() == text][0]
    assert item.status is ItemStatus.UNCERTAIN
