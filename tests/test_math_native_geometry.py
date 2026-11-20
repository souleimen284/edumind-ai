"""Regression tests for the reliability redesign (character-level layout, local scripts, limits, bars,
neighbour propagation, ln/In). Real-page tests use coordinates/pages found in the visual audit and are
skipped when the sample book is absent; the synthetic ones use real span coordinates."""

from pathlib import Path

import pytest

from edumind.math.models import ItemStatus, PageStatus
from edumind.math.native_extractor import NativeExtractor, Span, build_segments, items_from_segments, normalize_ln

PDF = Path(__file__).resolve().parents[1] / "data" / "sample_courses" / "math_bac technique_book.pdf"
needs_pdf = pytest.mark.skipif(not PDF.exists(), reason="sample PDF not available")
_cache: dict[int, object] = {}


def page(n):
    if n not in _cache:
        _cache[n] = NativeExtractor().extract_page(PDF, n)
    return _cache[n]


def find(n, needle):
    return [it for it in page(n).items if needle in it.text]


def sp(text, x0, x1, base, size=12.0, font="ArialMT", ix0=None, ix1=None):
    return Span(text, font, size, x0, base - 0.77 * size, x1, base + 0.23 * size, base, ix0, ix1)


def items(spans):
    return items_from_segments(build_segments(spans), 1)


# ---- ln / In ------------------------------------------------------------------------------
def test_ln_normalized_only_with_relation_and_math_argument():
    text, norms, ambiguous = normalize_ln("1 + In x = 0")
    assert text == "1 + ln x = 0" and norms == ("In->ln@4",) and not ambiguous


@pytest.mark.parametrize("raw", ["In x", "Calculer In x", "In 2", "la fonction In est", "Indice In", "In"])
def test_ambiguous_in_is_left_untouched_and_flagged(raw):
    text, norms, ambiguous = normalize_ln(raw)
    assert text == raw and norms == () and ambiguous is True


def test_normalization_never_overwrites_the_original_text():
    raw = "In(6) = In(2x3) = In2 + In3"
    text, norms, _ = normalize_ln(raw)
    assert raw == "In(6) = In(2x3) = In2 + In3"  # input unchanged
    assert len(norms) == 4 and text.count("ln") == 4


def test_ambiguous_in_item_is_not_reliable():
    spans = [sp("la fonction In", 60.0, 150.0, 300.0, ix0=60.0, ix1=150.0)]
    found = items(spans)
    assert all(it.status is not ItemStatus.RELIABLE for it in found if "In" in it.text and "ln_in_ambiguous" in it.reasons)


@needs_pdf
def test_real_p120_ln_is_normalized_with_every_change_recorded_and_raw_text_kept():
    [it] = find(120, "ln(6)")
    assert it.status is ItemStatus.RELIABLE
    assert it.raw_text == "In(6) = In(2x3) = In2 + In3"
    assert it.normalizations == ("In->ln@0", "In->ln@8", "In->ln@18", "In->ln@24")


@needs_pdf
def test_real_items_with_normalizations_always_keep_raw_text():
    for n in (120, 121, 122, 125, 136, 139):
        for it in page(n).items:
            if it.normalizations:
                assert it.raw_text and it.raw_text != it.text
                assert "In" in it.raw_text


# ---- missing exponents / subscripts (local baseline) ---------------------------------------
@needs_pdf
@pytest.mark.parametrize(
    "n, expected",
    [
        (112, "F(x) = x^{4} +2 si x ≥ 0"),  # 9 pt exponent on a 12 pt base
        (66, "f : x → x^{n} ; x ≥ 0 et n ≥ 1"),
        (149, "C' = S_{D}(C)"),
        (32, "x_{1}< x_{2} < x_{3}"),
    ],
)
def test_real_scripts_are_attached_to_their_base(n, expected):
    hits = [it for it in page(n).items if expected in it.text]
    assert hits and all(it.status is ItemStatus.RELIABLE for it in hits)


# ---- integral / summation limits -----------------------------------------------------------
@needs_pdf
def test_real_p116_summation_limits_are_grouped():
    [it] = find(116, "1000")
    assert it.text == "∑_{k=1}^{1000}k" and it.status is ItemStatus.RELIABLE


@needs_pdf
def test_real_p189_incomplete_integral_bounds_are_not_reliable():
    hits = find(189, "∫")
    assert hits and not any(it.status is ItemStatus.RELIABLE and "e−2" in it.text and "0" not in it.text for it in hits)
    assert any(it.status is not ItemStatus.RELIABLE for it in hits)


# ---- overlines (ink extents) ---------------------------------------------------------------
@needs_pdf
def test_real_p224_and_p310_overlines_are_reconstructed_natively():
    assert any("\\overline{z}" in it.text and it.status is ItemStatus.RELIABLE for it in page(224).items)
    [it] = find(310, "\\overline{A}")
    assert it.status is ItemStatus.RELIABLE and it.text == "c) Calculer p(\\overline{A}∩B)"


@needs_pdf
def test_real_p322_unresolved_overline_goes_to_vision():
    [it] = find(322, "M/T")
    assert it.status is ItemStatus.REQUIRES_VISION and "overline_unresolved" in it.reasons


# ---- arrows (private font) go to vision, never silently reliable ----------------------------
@needs_pdf
def test_real_p163_p164_arrow_lines_are_not_reliable():
    for n in (163, 164):
        hits = find(n, "(O, i, j)")
        assert hits and all(it.status is not ItemStatus.RELIABLE for it in hits)


# ---- operator / operand ordering ------------------------------------------------------------
@needs_pdf
def test_real_p130_operator_order_is_kept():
    [it] = find(130, "−2 − ln x > 0")
    assert "⇔−2 > ln x ⇔" in it.text and it.text.endswith("e^{−2} > x")


@needs_pdf
def test_real_p272_interleaved_symbol_span_is_split_per_character():
    for needle in ("c) P: 2x − y + z +1= 0", "d) P: x + 2z −1= 0"):
        [it] = find(272, needle)
        assert it.status is ItemStatus.RELIABLE


# ---- faithful source artifacts must NOT be flagged ------------------------------------------
@needs_pdf
def test_real_p292_faithful_source_artifact_is_kept_as_read():
    [it] = find(292, "R^{2")
    assert it.status is ItemStatus.RELIABLE and "R^{2,.}" in it.text  # the book itself prints ', .' there


@needs_pdf
def test_real_p83_faithful_gap_is_kept_reliable():
    hits = [it for it in find(83, "Tracer") if it.text.startswith("c) Tracer")]
    assert hits and all(it.status is ItemStatus.RELIABLE for it in hits)


# ---- neighbour propagation / orphan handling ------------------------------------------------
@needs_pdf
def test_real_fraction_part_neighbours_downgrade_the_trailing_fragment():
    [it] = [i for i in page(55).items if i.text.strip() == "; a = 1"]
    assert it.status is ItemStatus.UNCERTAIN and "adjacent_uncertain" in it.reasons
    [it] = [i for i in page(205).items if i.text.strip() == "< 0."]
    assert it.status is ItemStatus.UNCERTAIN


# ---- uncertainty stays local ----------------------------------------------------------------
def test_far_away_good_line_stays_reliable_next_to_a_bad_formula():
    good = [sp("f(x) = 2x + 1", 60.0, 150.0, 200.0, ix0=60.0, ix1=150.0)]
    bad = [  # a lone private-font arrow glyph far below
        sp("2", 60.0, 66.0, 500.0, ix0=60.0, ix1=66.0),
        sp("", 70.0, 80.0, 500.0, font="MT-Extra", ix0=70.0, ix1=80.0),
    ]
    found = items(good + bad)
    by_text = {it.text: it for it in found}
    assert by_text["f(x) = 2x + 1"].status is ItemStatus.RELIABLE
    assert any(it.status is ItemStatus.REQUIRES_VISION for it in found)


@needs_pdf
def test_real_page_marks_only_local_regions_for_vision():
    pg = page(310)
    reliable = [it for it in pg.items if it.status is ItemStatus.RELIABLE]
    assert reliable and pg.status is PageStatus.NEEDS_VISION
    flagged = [it.bbox for it in pg.items if it.status is not ItemStatus.RELIABLE]
    assert sorted(pg.vision_regions) == sorted(flagged)
    assert len(pg.vision_regions) < len(pg.items)


@needs_pdf
def test_real_original_page_text_is_independent_of_reconstruction():
    pg = page(120)
    assert "In(6)" in pg.original_text or "In" in pg.original_text
    assert "ln(6)" not in pg.original_text
