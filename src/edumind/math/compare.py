"""Mathematical equivalence of short answers (Milestone 6, Phase 5).

`compare_answers(expected, submitted)` decides whether two answers are the same mathematical
object, ignoring formatting: `2x + 1` vs `1+2*x`, `\\frac{1}{2}` vs `0,5`, `y = 2x+1` vs `2x+1 = y`,
`f'(x)=2x` vs `2x`.

Safety: student input is NEVER evaluated as Python. Text is first reduced to a whitelist of
characters and identifiers; anything else (words, attribute access, calls to unknown functions,
dunder names) makes the answer "unparseable", which is not an error: the caller falls back to the
LLM. Sympy is only given tokens from the whitelist.

The result is deliberately three-valued:
    equivalent  - both parsed and are provably/numerically identical
    different   - both parsed and are not equivalent
    unknown     - at least one side is not a recognizable mathematical expression
Only "equivalent" ever changes a grade automatically; "different" is a hint for the LLM grader.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass

import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

_TRANSFORMS = standard_transformations + (implicit_multiplication_application, convert_xor)

_FUNCTIONS = {
    "sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "ln": sp.log, "log": sp.log,
    "exp": sp.exp, "sqrt": sp.sqrt, "abs": sp.Abs, "arctan": sp.atan,
    "arcsin": sp.asin, "arccos": sp.acos, "sinh": sp.sinh, "cosh": sp.cosh, "tanh": sp.tanh,
}
_SYMBOLS = {name: sp.Symbol(name) for name in "xyztnkabcmpqrsuvw"}
_CONSTANTS = {"pi": sp.pi, "e": sp.E, "i": sp.I}
# `e` and `i` as bare names are constants, but single letters in the symbol table must not
# silently shadow them: the constants win.
_LOCALS = {**_SYMBOLS, **_FUNCTIONS, **_CONSTANTS, "oo": sp.oo}
_ALLOWED_NAMES = set(_LOCALS)
# What the parser's generated code needs in order to build numbers and sums; no builtins.
_GLOBALS = {"Integer": sp.Integer, "Float": sp.Float, "Rational": sp.Rational,
            "Symbol": sp.Symbol, "Function": sp.Function}

_LATEX_REPLACEMENTS = [
    (r"\\left|\\right", ""),
    (r"\\,|\\;|\\!|\\ ", " "),
    (r"\\cdot|\\times", "*"),
    (r"\\dfrac|\\tfrac", r"\\frac"),
    (r"\\pi", "pi"),
    (r"\\infty", "oo"),
    (r"\\(sin|cos|tan|ln|log|exp|arctan|arcsin|arccos|sinh|cosh|tanh)\b", r"\1"),
]
_ALLOWED_CHARS = re.compile(r"^[0-9A-Za-z_+\-*/^().,=\s'<>]*$")


@dataclass(frozen=True)
class Comparison:
    verdict: str  # "equivalent" | "different" | "unknown"
    detail: str = ""
    numerically_close: bool = False  # different, but within rounding distance (e.g. 0.33 vs 1/3)

    @property
    def equivalent(self) -> bool:
        return self.verdict == "equivalent"


def _replace_frac_and_sqrt(text: str) -> str:
    """\\frac{a}{b} -> ((a)/(b)); \\sqrt{a} -> sqrt(a); x^{n} -> x^(n). Innermost first."""
    pattern_frac = re.compile(r"\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
    pattern_sqrt = re.compile(r"\\sqrt\s*\{([^{}]*)\}")
    pattern_pow = re.compile(r"\^\s*\{([^{}]*)\}")
    for _ in range(20):
        new = pattern_frac.sub(r"((\1)/(\2))", text)
        new = pattern_sqrt.sub(r"sqrt(\1)", new)
        new = pattern_pow.sub(r"^(\1)", new)
        if new == text:
            break
        text = new
    return text


def normalize_text(raw: str) -> str:
    text = raw.strip()
    text = re.sub(r"^\$+|\$+$", "", text).strip()
    text = text.replace("−", "-").replace("–", "-").replace("×", "*").replace("·", "*")
    text = text.replace("÷", "/").replace("²", "^2").replace("³", "^3").replace("√", "sqrt")
    text = text.replace("π", "pi").replace("∞", "oo")
    text = text.replace("\\(", "").replace("\\)", "").replace("\\[", "").replace("\\]", "")
    for pattern, replacement in _LATEX_REPLACEMENTS:
        text = re.sub(pattern, replacement, text)
    text = _replace_frac_and_sqrt(text)
    text = text.replace("{", "(").replace("}", ")")
    # French decimal comma between digits ("0,5") becomes a dot; commas elsewhere are kept
    # (they separate list items and make the answer "unknown").
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    # a trailing sentence period is not part of the answer
    text = re.sub(r"\.\s*$", "", text)
    return text


_CHAIN_POWER = re.compile(r"\^\s*\(?\s*\w+\s*\)?\s*\^")


def _too_big(text: str) -> bool:
    """Reject inputs that could make exact evaluation explode (9^9^9, 99999999^99999999)."""
    if "**" in text or _CHAIN_POWER.search(text):
        return True
    if any(len(number) > 6 for number in re.findall(r"\d+", text)):
        return True
    return any(int(e) > 1000 for e in re.findall(r"\^\s*\(?\s*(\d+)", text))


def _is_candidate(text: str) -> bool:
    if not text or len(text) > 200 or not _ALLOWED_CHARS.match(text):
        return False
    if "__" in text or _too_big(text):
        return False
    names = re.findall(r"[A-Za-z_]+", text)
    has_math_symbol = bool(re.search(r"[0-9+\-*/^=()]", text))
    # Implicit products such as "2xy" are split by the parser into letters. Multi-letter names
    # are accepted if they are known functions/constants, or products of known symbols inside
    # a text that also has digits/operators (so the bare word "car" is not read as c*a*r).
    for name in names:
        if name in _ALLOWED_NAMES:
            continue
        if has_math_symbol and len(name) <= 4 and all(c in _SYMBOLS or c in "ei" for c in name):
            continue
        if len(name) == 1 and name in _SYMBOLS:
            continue
        return False
    single_letters_only = bool(names) and all(len(name) == 1 for name in names)
    return has_math_symbol or single_letters_only


def _strip_function_prefix(text: str) -> tuple[str, bool]:
    """'f(x) = 2x' / \"f'(x)=2x\" -> ('2x', True). Only a single function-name prefix is removed."""
    match = re.match(r"^\s*[A-Za-z]\w*\s*'*\s*\(\s*[a-z]\s*\)\s*=\s*(.+)$", text)
    if match and "=" not in match.group(1):
        return match.group(1), True
    return text, False


def _parse(text: str) -> sp.Expr | None:
    try:
        expr = parse_expr(text, local_dict=dict(_LOCALS), global_dict=dict(_GLOBALS), transformations=_TRANSFORMS,
                          evaluate=True)
    except Exception:  # noqa: BLE001 - any parser failure means "not an expression"
        return None
    return expr if isinstance(expr, sp.Basic) else None


def parse_answer(raw: str) -> sp.Basic | None:
    """Parse an answer into a sympy object (expression or equation), or None."""
    text = normalize_text(raw)
    text = re.sub(r"^\s*(?:r[ée]ponse|answer|r[ée]sultat)\s*:\s*", "", text, flags=re.I)
    if text.count("=") > 1 or "<" in text or ">" in text:
        return None
    text, _ = _strip_function_prefix(text)
    if not _is_candidate(text):
        return None
    if "=" in text:
        left, right = (part.strip() for part in text.split("=", 1))
        if not left or not right or not _is_candidate(left) or not _is_candidate(right):
            return None
        a, b = _parse(left), _parse(right)
        if a is None or b is None:
            return None
        return sp.Eq(a, b, evaluate=False)
    return _parse(text)


def _numeric_agree(a: sp.Expr, b: sp.Expr, tries: int = 6) -> bool | None:
    """Compare two expressions at random real points. None if no valid sample point."""
    symbols = sorted((a.free_symbols | b.free_symbols), key=lambda s: s.name)
    rng = random.Random(20261124)  # deterministic
    agreed = 0
    for _ in range(tries * 3):
        point = {s: sp.Rational(rng.randint(-40, 40), rng.randint(3, 17)) for s in symbols}
        try:
            va, vb = complex(a.subs(point).evalf()), complex(b.subs(point).evalf())
        except Exception:  # noqa: BLE001 - undefined point (division by zero, log of negative...)
            continue
        if any(v != v or abs(v) == float("inf") for v in (va, vb)):
            continue
        if abs(va - vb) > 1e-9 * max(1.0, abs(va), abs(vb)):
            return False
        agreed += 1
        if agreed >= tries:
            return True
    return True if agreed else None


_MAX_SIMPLIFY_OPS = 60


def _expr_equal(a: sp.Expr, b: sp.Expr) -> bool | None:
    try:
        difference = a - b
        if sp.count_ops(difference) <= _MAX_SIMPLIFY_OPS and sp.simplify(difference) == 0:
            return True
    except Exception:  # noqa: BLE001
        pass
    return _numeric_agree(a, b)


def _equation_residual(eq: sp.Eq) -> sp.Expr:
    return eq.lhs - eq.rhs


def compare_answers(expected: str, submitted: str) -> Comparison:
    """Three-valued comparison of two answers (see module docstring)."""
    if not expected or not submitted or not expected.strip() or not submitted.strip():
        return Comparison("unknown", "empty answer")
    exp, sub = parse_answer(expected), parse_answer(submitted)
    if exp is None or sub is None:
        return Comparison("unknown", "not a recognizable mathematical expression")
    exp_eq, sub_eq = isinstance(exp, sp.Eq), isinstance(sub, sp.Eq)
    if exp_eq != sub_eq:
        # 'y = 2x+1' against '2x+1': accept when the equation just names the expression.
        eq, other = (exp, sub) if exp_eq else (sub, exp)
        if eq.lhs.is_Symbol and not eq.rhs.has(eq.lhs):
            equal = _expr_equal(eq.rhs, other)
            if equal is True:
                return Comparison("equivalent", "equation names the same expression")
            if equal is False:
                return Comparison("different", "expressions are not equivalent")
        return Comparison("unknown", "an equation was compared with an expression")
    if exp_eq:
        r1, r2 = _equation_residual(exp), _equation_residual(sub)
        # the same equation up to a nonzero constant factor: r1 / r2 is a constant
        try:
            quotient = r1 / r2
            ratio = sp.simplify(quotient) if sp.count_ops(quotient) <= _MAX_SIMPLIFY_OPS else None
        except Exception:  # noqa: BLE001
            ratio = None
        if ratio is not None and ratio.is_number and ratio != 0:
            return Comparison("equivalent", "same equation up to a constant factor")
        if r2 == 0 or r1 == 0:
            return Comparison("different", "equations differ")
        # numeric ratio test: r1/r2 constant at several points
        symbols = sorted(r1.free_symbols | r2.free_symbols, key=lambda s: s.name)
        ratios = []
        rng = random.Random(7)
        for _ in range(12):
            point = {s: sp.Rational(rng.randint(-30, 30), rng.randint(3, 11)) for s in symbols}
            try:
                v1, v2 = complex(r1.subs(point).evalf()), complex(r2.subs(point).evalf())
            except Exception:  # noqa: BLE001
                continue
            if abs(v2) < 1e-9:
                continue
            ratios.append(v1 / v2)
        if len(ratios) >= 3 and all(abs(r - ratios[0]) < 1e-9 * max(1, abs(ratios[0])) for r in ratios):
            return Comparison("equivalent", "same equation up to a constant factor")
        return Comparison("different", "equations differ")
    equal = _expr_equal(exp, sub)
    if equal is True:
        return Comparison("equivalent", "expressions are equal")
    if equal is None:
        return Comparison("unknown", "could not evaluate")
    close = False
    try:
        if not exp.free_symbols and not sub.free_symbols:
            ve, vs = float(exp.evalf()), float(sub.evalf())
            close = abs(ve - vs) <= 0.01 * max(1.0, abs(ve))
    except Exception:  # noqa: BLE001
        pass
    return Comparison("different", "expressions are not equivalent", numerically_close=close)
