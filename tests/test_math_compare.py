"""Phase 5: mathematical equivalence of answers (no LLM involved)."""

import pytest

from edumind.math.compare import compare_answers, normalize_text, parse_answer


@pytest.mark.parametrize("expected,submitted", [
    ("2x+1", "1 + 2*x"),
    ("2x + 1", "x*2+1"),
    ("\\frac{1}{2}", "0,5"),
    ("1/2", "\\dfrac{2}{4}"),
    ("x^2 - 1", "(x-1)(x+1)"),
    ("y = 2x + 1", "2x + 1 = y"),
    ("y = 2x + 1", "2x+1"),
    ("f'(x) = 2x", "2x"),
    ("$\\sqrt{2}$", "sqrt(2)"),
    ("e^{2x}", "exp(2x)"),
    ("\\ln(x)", "ln(x)"),
    ("2x - 4 = 0", "x - 2 = 0"),
    ("1.5", "3/2"),
    ("\\pi/2", "pi / 2"),
    ("sin(x)^2 + cos(x)^2", "1"),
    ("−3", "-3"),
    ("(x+1)^2", "x^2+2x+1"),
])
def test_equivalent_forms(expected, submitted):
    result = compare_answers(expected, submitted)
    assert result.verdict == "equivalent", (expected, submitted, result)


@pytest.mark.parametrize("expected,submitted", [
    ("2x+1", "2x-1"),
    ("1/2", "1/3"),
    ("x^2", "2x"),
    ("y = 2x + 1", "y = 2x - 1"),
    ("e^{2x}", "e^(x)*2"),
    ("3", "-3"),
])
def test_different_answers_are_not_equivalent(expected, submitted):
    assert compare_answers(expected, submitted).verdict == "different"


def test_rounding_is_flagged_not_accepted():
    result = compare_answers("1/3", "0.33")
    assert result.verdict == "different"
    assert result.numerically_close


@pytest.mark.parametrize("expected,submitted", [
    ("la dérivée de f", "f prime"),
    ("a continuous function", "car"),
    ("", "2x"),
    ("2x", ""),
    ("x < 3", "x < 3"),  # inequalities are not handled: unknown, never auto-accepted
    ("[1;2]", "[1;2]"),
])
def test_unrecognized_text_is_unknown(expected, submitted):
    assert compare_answers(expected, submitted).verdict == "unknown"


@pytest.mark.parametrize("hostile", [
    "__import__('os').system('echo hi')",
    "().__class__.__bases__",
    "open('/etc/passwd').read()",
    "x.__class__",
    "lambda: 1",
    "exec('1')",
    "9**9**9**9",  # not special-cased, must still return promptly and not crash
])
def test_hostile_input_is_never_executed(hostile):
    result = compare_answers("2x", hostile)
    assert result.verdict in {"unknown", "different"}
    assert parse_answer("__import__('os')") is None


def test_normalize_handles_latex_and_french_decimal():
    assert normalize_text("$\\frac{3}{4}$") == "((3)/(4))"
    assert normalize_text("0,75.") == "0.75"
    assert "^(2)" in normalize_text("x^{2}")
