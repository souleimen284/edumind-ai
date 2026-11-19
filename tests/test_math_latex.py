import pytest

from edumind.math.latex_validator import strip_math_delimiters, validate_latex


@pytest.mark.parametrize(
    "latex",
    [
        r"\int_{a}^{b} u'(x)v(x)\,dx = \left[u(x)v(x)\right]_{a}^{b} - \int_{a}^{b} u(x)v'(x)\,dx",
        r"\frac{1}{2}x^{2}",
        r"$$\sqrt[3]{x}$$",
        r"\begin{pmatrix}1&2\\3&4\end{pmatrix}",
        r"\sum_{k=0}^{n} k = \frac{n(n+1)}{2}",
        r"\lim_{x \to +\infty} \frac{\ln x}{x} = 0",
        r"x \leq 4 \Rightarrow x^{2} \leq 16",
        r"\overrightarrow{AB} \cdot \overrightarrow{AC}",
        r"x_1^2",
        r"a^{b^{c}}",
    ],
)
def test_valid_latex(latex):
    result = validate_latex(latex)
    assert result.valid, result.errors


@pytest.mark.parametrize(
    "latex, fragment",
    [
        (r"\frac{1}", "missing an argument"),
        (r"\frac{}{2}", "empty argument"),
        (r"x^", "without argument"),
        (r"x^2^3", "double superscript"),
        (r"\left( x", "without \\right"),
        (r"x \right)", "without \\left"),
        (r"{x", "unbalanced {"),
        (r"x}", "unbalanced }"),
        (r"\foo{x}", "unknown command"),
        (r"\begin{pmatrix}1\end{bmatrix}", "mismatched"),
        (r"\begin{pmatrix}1", "unclosed environment"),
        ("∫ x dx", "unicode math symbol"),
        ("a $ b", "stray $"),
        (r"\sqrt", "missing an argument"),
        ("", "empty expression"),
        ("   ", "empty expression"),
        ("x�", "replacement character"),
    ],
)
def test_invalid_latex(latex, fragment):
    result = validate_latex(latex)
    assert not result.valid
    assert any(fragment in error for error in result.errors), result.errors


def test_none_is_invalid():
    assert not validate_latex(None).valid


def test_strip_delimiters():
    assert strip_math_delimiters(" $x^2$ ") == "x^2"
    assert strip_math_delimiters(r"\[ x \]") == "x"
    assert strip_math_delimiters("x") == "x"
