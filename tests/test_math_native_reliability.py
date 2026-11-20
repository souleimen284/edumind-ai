"""Regression tests for the false-"reliable" bug found on pages 188 and 242 of the sample book.

Span coordinates for the page-242 cases are the real ones from the PDF. The principle under test:
an expression may only be reliable when nothing uncertain sits on, above or below it.
"""

from pathlib import Path

import pytest

from edumind.math.models import ItemStatus, PageStatus
from edumind.math.native_extractor import NativeExtractor, Span, build_segments, items_from_segments

ARIAL = "ArialMT"
PDF = Path(__file__).resolve().parents[1] / "data" / "sample_courses" / "math_bac technique_book.pdf"


def sp(text, x0, x1, base, size=12.0, font=ARIAL, ix0=None, ix1=None, y0=None, y1=None):
    return Span(
        text, font, size, x0, base - 0.77 * size if y0 is None else y0, x1,
        base + 0.23 * size if y1 is None else y1, base, ix0, ix1,
    )


def items(spans, bars=None):
    return items_from_segments(build_segments(spans, bars), 1)


def reliable_texts(found):
    return [it.text for it in found if it.status is ItemStatus.RELIABLE]


# ---- page 242, "2) 5x^2 - 3x + 1 = 0": real coordinates -------------------------------------
def line_5x2_spans():
    return [
        sp("2)  5 x  ", 77.1, 122.4, 252.7, ix0=77.1, ix1=110.2, y0=243.1, y1=255.1),
        sp("2", 110.4, 114.3, 247.4, size=6.9, y0=241.9, y1=248.8),
        sp("−", 124.8, 131.4, 252.7, font="Symbol", y0=243.1, y1=255.1),
        sp("  3", 133.8, 147.0, 252.7, ix0=140.4, ix1=147.0, y0=243.1, y1=255.1),
        sp(" x  ", 146.8, 162.7, 252.7, ix0=149.0, ix1=155.0, y0=243.1, y1=255.1),
        sp("+", 164.8, 171.4, 252.7, font="Symbol", y0=243.1, y1=255.1),
        sp("  1  ", 173.8, 193.4, 252.7, ix0=180.0, ix1=186.0, y0=243.1, y1=255.1),
        sp("=", 196.3, 202.9, 252.7, font="Symbol", y0=243.1, y1=255.1),
        sp("  0 ", 205.9, 222.2, 252.7, ix0=212.0, ix1=219.0, y0=243.1, y1=255.1),
    ]


def test_superscript_attaches_to_base_despite_trailing_spaces():
    found = items(line_5x2_spans())
    assert not any("orphan_script" in it.reasons for it in found)
    [item] = found
    assert item.status is ItemStatus.RELIABLE
    assert "5 x^{2}" in item.text and "x^{2}" in (item.latex or "")
    assert item.latex_valid is True


def test_without_the_superscript_the_line_is_never_reliable():
    spans = [s for s in line_5x2_spans() if s.text != "2"]
    # the exponent floats over the line but is too far left of the base glyph to attach
    spans.append(sp("2", 98.0, 101.9, 247.4, size=6.9, y0=241.9, y1=248.8))
    found = items(spans)
    assert any("orphan_script" in it.reasons for it in found)
    line = next(it for it in found if "= 0" in it.text)
    assert line.status is ItemStatus.UNCERTAIN and line.latex is None
    assert reliable_texts(found) == []


# ---- page 242, "2) z z̄ + z − z̄ = 5 + 4i": real coordinates incl. the "__" overline glyphs ---
def conjugate_line_spans():
    return [
        sp("2)  z z  ", 78.7, 124.0, 437.9, ix0=78.7, ix1=114.1, y0=428.6, y1=440.6),
        sp("+", 126.2, 132.8, 437.9, font="Symbol", y0=428.3, y1=440.3),
        sp("  z  -  z  ", 135.2, 183.8, 437.9, ix0=141.7, ix1=173.9, y0=428.6, y1=440.6),
        sp("=", 186.7, 193.3, 437.9, font="Symbol", y0=428.3, y1=440.3),
        sp("  5 ", 196.3, 212.6, 437.9, ix0=202.8, ix1=209.4, y0=428.6, y1=440.6),
        sp("+", 214.7, 221.3, 437.9, font="Symbol", y0=428.3, y1=440.3),
        sp(" 4 i ", 223.8, 242.6, 437.9, ix0=227.0, ix1=239.4, y0=428.6, y1=440.6),
        sp("__", 107.3, 114.9, 424.7, size=6.9, y0=419.3, y1=426.3),
        sp("__", 167.0, 174.6, 424.7, size=6.9, y0=419.3, y1=426.3),
    ]


def test_conjugate_bars_are_not_silently_lost():
    found = items(conjugate_line_spans())
    assert any("overline_glyph" in it.reasons for it in found)
    equation = next(it for it in found if "=" in it.text and "5 + 4" in it.text)
    assert equation.status is ItemStatus.UNCERTAIN and equation.latex is None
    assert "adjacent_uncertain" in equation.reasons
    assert not any("z z" in t for t in reliable_texts(found))


def test_z_squared_minus_2i_zbar_is_uncertain():
    spans = [
        sp("4) z  ", 78.7, 100.0, 520.0, ix0=78.7, ix1=96.0),
        sp("2", 96.2, 100.0, 514.7, size=6.9),
        sp("-  2 i z   = 0", 102.0, 160.0, 520.0, ix0=104.0, ix1=156.0),
        sp("_", 132.0, 138.0, 507.0, size=6.9, y0=501.6, y1=508.6),
    ]
    found = items(spans)
    assert found and all(it.status is ItemStatus.UNCERTAIN for it in found if "= 0" in it.text)
    assert any("z^{2}" in it.text for it in found)  # the exponent itself is read correctly
    assert reliable_texts(found) == [] or all("= 0" not in t for t in reliable_texts(found))


# ---- page 188: integrals --------------------------------------------------------------------
def fraction_integral_spans():
    """integral_0^1 (2x+1)/(x^2+x+1)^2 dx : the integrand is a stacked fraction."""
    return [
        sp("∫", 62.2, 67.2, 189.0, size=18.0, font="Symbol", y0=174.6, y1=192.6),
        sp("0", 69.5, 73.4, 192.8, size=6.9, y0=187.4, y1=194.4),
        sp("1", 69.5, 73.4, 176.0, size=6.9, y0=170.6, y1=177.6),
        sp("2x+1", 85.0, 112.0, 181.0, y0=172.0, y1=184.0),
        sp("(x+x+1)", 78.0, 122.0, 200.9, y0=191.6, y1=203.6),
        sp("dx", 133.2, 144.5, 186.7, y0=177.6, y1=189.6),
    ]


def test_integral_with_missing_fraction_integrand_is_uncertain():
    found = items(fraction_integral_spans(), bars=[(75.5, 133.2, 185.2)])
    assert found and all(it.status is not ItemStatus.RELIABLE for it in found)
    assert any(it.status is ItemStatus.REQUIRES_VISION and "fraction_bar" in it.reasons for it in found)
    assert reliable_texts(found) == []
    assert not any(it.latex for it in found)


def test_integral_alone_or_without_integrand_is_flagged():
    for text in ("∫", "∫ dx"):
        spans = [
            sp(text, 62.2, 90.0, 189.0, y0=177.0, y1=192.0),
            sp("0", 69.5, 73.4, 192.8, size=6.9),
            sp("1", 69.5, 73.4, 182.0, size=6.9),
        ]
        found = items(spans)
        assert found and all(it.status is ItemStatus.UNCERTAIN for it in found), text
        assert any("missing_integrand" in it.reasons for it in found)


def test_pi_over_two_as_integral_bound_is_not_returned_as_pi2():
    spans = [
        sp("∫", 62.0, 67.0, 189.0, size=18.0, font="Symbol", y0=174.6, y1=192.6),
        sp("0", 69.5, 73.4, 192.8, size=6.9, y0=187.4, y1=194.4),
        sp("π", 69.5, 74.0, 177.0, size=6.9, y0=171.7, y1=178.6),
        sp("2", 70.5, 74.0, 186.0, size=6.9, y0=180.6, y1=187.5),
        sp("sin 2x dx", 78.0, 125.0, 189.0, y0=179.8, y1=191.8),
    ]
    found = items(spans, bars=[(68.5, 75.5, 179.4)])
    assert found and all(it.status is not ItemStatus.RELIABLE for it in found)
    assert any("fraction_bar" in it.reasons for it in found)
    assert reliable_texts(found) == [] and not any(it.latex for it in found)


# ---- neighbour propagation: generic guarantees ----------------------------------------------
def test_orphan_on_the_line_makes_the_line_uncertain_but_far_lines_stay_reliable():
    spans = [
        sp("y = x + 1", 50.0, 110.0, 100.0, ix0=50.0, ix1=108.0),
        sp("9", 80.0, 84.0, 90.0, size=6.9),  # orphan floating over the line
        sp("u = v + 2", 50.0, 110.0, 160.0, ix0=50.0, ix1=108.0),  # far below: unaffected
    ]
    found = {it.text: it for it in items(spans)}
    assert found["y = x + 1"].status is ItemStatus.UNCERTAIN
    assert "adjacent_uncertain" in found["y = x + 1"].reasons
    assert found["u = v + 2"].status is ItemStatus.RELIABLE


def test_normal_line_spacing_does_not_spread_uncertainty_to_next_line():
    spans = [
        sp("2)  z z  ", 78.7, 124.0, 437.9, ix0=78.7, ix1=114.1),
        sp("__", 107.3, 114.9, 424.7, size=6.9),
        sp("3) w + 9 = 0", 78.7, 140.0, 455.6, ix0=78.7, ix1=138.0),  # next exercise line (17.7 pt below)
    ]
    found = {it.text: it for it in items(spans)}
    assert found["3) w + 9 = 0"].status is ItemStatus.RELIABLE


def test_uncertain_element_beside_but_not_overlapping_horizontally_is_ignored():
    spans = [sp("y = x + 1", 50.0, 110.0, 100.0, ix0=50.0, ix1=108.0), sp("9", 300.0, 304.0, 92.0, size=6.9)]
    [item] = [it for it in items(spans) if it.text == "y = x + 1"]
    assert item.status is ItemStatus.RELIABLE


def test_script_far_from_base_is_not_attached():
    spans = [sp("x = y", 50.0, 80.0, 100.0, ix0=50.0, ix1=78.0), sp("2", 95.0, 99.0, 95.0, size=6.9)]
    found = items(spans)
    assert any("orphan_script" in it.reasons for it in found)
    assert not any(it.status is ItemStatus.RELIABLE and "^{2}" in it.text for it in found)


def test_fraction_bar_next_to_formula_blocks_reliability():
    spans = [
        sp("f(x) = 1 + x", 50.0, 120.0, 100.0, ix0=50.0, ix1=118.0, y0=91.0, y1=103.0),
        sp("1", 80.0, 86.0, 85.0, y0=76.0, y1=88.0),
    ]
    found = items(spans, bars=[(70.0, 100.0, 89.5)])
    assert all(it.status is not ItemStatus.RELIABLE for it in found)
    assert any(it.status is ItemStatus.REQUIRES_VISION for it in found)


# ---- real PDF (skipped when the book is not present) ----------------------------------------
@pytest.mark.skipif(not PDF.exists(), reason="sample PDF not available")
def test_real_pages_242_and_188_have_no_known_false_reliable_formulas():
    extractor = NativeExtractor()
    p242 = extractor.extract_page(PDF, 242)
    texts = [it.text for it in p242.items if it.status is ItemStatus.RELIABLE]
    joined = "\n".join(texts)
    assert "5 x − 3x" not in joined and "z z +" not in joined and "z − 2 i z" not in joined
    assert any("5 x^{2}" in t for t in texts)  # the corrected line is read right and kept reliable
    p188 = extractor.extract_page(PDF, 188)
    bad = [it for it in p188.items if it.status is ItemStatus.RELIABLE and ("π2" in it.text or it.text.strip() in {"∫_{0}^{1}", "∫_{1}^{2}", "∫_{2}^{3}"})]
    assert bad == []
    assert p242.status is PageStatus.NEEDS_VISION and p188.status is PageStatus.NEEDS_VISION


# ---- second round: cases found while comparing with the rendered pages ----------------------
def test_missing_plus_sign_between_terms_is_flagged():
    """p242 exercise 6: '2x^3 - 5x^2 [+] 4x - 1 = 0' - the '+' is absent from the text layer (12 pt hole)."""
    spans = [
        sp("6)  2 ", 77.1, 103.7, 348.2, ix0=77.1, ix1=100.5),
        sp("x", 103.6, 109.6, 348.2),
        sp("3", 109.8, 113.7, 342.9, size=6.9),
        sp("- 5 x", 115.3, 138.0, 348.2),
        sp("2", 138.2, 142.1, 342.9, size=6.9),
        sp("4 x - 1 ", 154.3, 190.2, 348.2, ix0=154.3, ix1=187.0),
        sp("=", 193.1, 199.7, 348.2, font="Symbol"),
        sp("0", 202.1, 208.0, 348.2),
    ]
    found = items(spans)
    assert found and all(it.status is ItemStatus.UNCERTAIN for it in found)
    assert any("inter_element_gap" in it.reasons for it in found)


def test_integral_sign_and_integrand_on_different_baselines_stay_one_formula():
    """p188 exercise 5: the 18 pt integral sign sits 4 pt lower than the 12 pt integrand."""
    spans = [
        sp("∫", 318.2, 323.1, 409.0, size=18.0, font="Symbol", y0=394.6, y1=412.6),
        sp("0", 324.3, 328.2, 411.5, size=6.9, y0=406.2, y1=413.1),
        sp("1", 325.7, 329.5, 395.5, size=6.9, y0=390.2, y1=397.1),
        sp("xe", 330.5, 341.1, 404.9, y0=395.7, y1=407.7),
        sp("dx", 346.6, 357.9, 404.9, y0=395.7, y1=407.7),
    ]
    found = items(spans)
    assert len(found) == 1
    assert found[0].text.startswith("∫_{0}^{1}") and "dx" in found[0].text


def test_integrand_cannot_be_reliable_when_its_integral_sign_is_uncertain():
    """If the sign were split off (as before), the integrand alone must not look complete."""
    spans = [
        sp("∫", 318.2, 323.1, 409.0, size=18.0, font="Symbol", y0=394.6, y1=412.6),
        sp("0", 324.3, 328.2, 411.5, size=6.9, y0=406.2, y1=413.1),
        sp("xe", 330.5, 341.1, 440.0, y0=431.0, y1=443.0),  # far enough below to be a separate row
        sp("x", 331.0, 335.0, 421.0, size=6.9, y0=415.0, y1=422.0),  # floating orphan over the integrand
    ]
    found = items(spans)
    assert all(it.status is ItemStatus.UNCERTAIN for it in found)
