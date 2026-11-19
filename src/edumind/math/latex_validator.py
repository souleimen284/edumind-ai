"""Dependency-free structural validation of LaTeX math fragments.

This is a conservative syntax check (balanced groups, known commands, argument
arity, matching environments). It cannot prove that a formula is *correct*;
correctness against the page is checked by comparing with the rendered PDF.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

ONE_ARG = {
    "sqrt", "overline", "underline", "vec", "hat", "bar", "tilde", "dot", "ddot", "text", "mathrm",
    "mathbf", "mathbb", "mathcal", "mathit", "operatorname", "boldsymbol", "widehat", "widetilde",
    "overrightarrow", "not",
}
TWO_ARG = {"frac", "dfrac", "tfrac", "binom", "dbinom", "overset", "underset"}
NO_ARG = {
    "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta", "theta", "vartheta",
    "iota", "kappa", "lambda", "mu", "nu", "xi", "pi", "varpi", "rho", "varrho", "sigma", "varsigma",
    "tau", "upsilon", "phi", "varphi", "chi", "psi", "omega", "Gamma", "Delta", "Theta", "Lambda",
    "Xi", "Pi", "Sigma", "Upsilon", "Phi", "Psi", "Omega", "infty", "partial", "nabla", "int",
    "iint", "iiint", "oint", "sum", "prod", "lim", "limsup", "liminf", "sup", "inf", "max", "min",
    "log", "ln", "exp", "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "det", "dim", "ker", "gcd", "deg", "arg", "Pr", "mod", "bmod", "pmod",
    "leq", "le", "geq", "ge", "neq", "ne", "approx", "equiv", "sim", "simeq", "cong", "propto",
    "ll", "gg", "in", "notin", "ni", "subset", "subseteq", "supset", "supseteq", "cup", "cap",
    "setminus", "emptyset", "varnothing", "forall", "exists", "nexists", "neg", "land", "lor",
    "wedge", "vee", "times", "cdot", "cdots", "ldots", "vdots", "ddots", "dots", "div", "pm", "mp",
    "circ", "bullet", "star", "ast", "oplus", "otimes", "to", "mapsto", "rightarrow", "leftarrow",
    "leftrightarrow", "Rightarrow", "Leftarrow", "Leftrightarrow", "longrightarrow", "implies",
    "iff", "uparrow", "downarrow", "angle", "perp", "parallel", "triangle", "prime", "ell", "hbar",
    "Re", "Im", "aleph", "quad", "qquad", "left", "right", "big", "Big", "bigg", "Bigg", "langle",
    "rangle", "lfloor", "rfloor", "lceil", "rceil", "mid", "vert", "Vert", "lbrace", "rbrace",
    "displaystyle", "textstyle", "limits", "nolimits", "begin", "end", "backslash", "degree",
    "cdotp", "colon", "because", "therefore", "overbrace", "underbrace", "stackrel", "choose",
}
KNOWN = ONE_ARG | TWO_ARG | NO_ARG
ENVIRONMENTS = {
    "matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix", "cases", "array", "aligned",
    "gathered", "split", "align", "align*", "gather", "gather*", "equation", "equation*",
}
UNICODE_MATH = set("∫∑∏√∞≤≥≠≈∈∉⊂⊃⊆⊇∪∩∀∃→↦⇒⇔±×÷∂∆∇−·αβγδεζηθικλμνξπρσςτυφχψωΓΔΘΛΞΠΣΦΨΩℝℕℤℚℂ")
DELIMITERS = set("()[]|./<>") | {"\\{", "\\}", "\\|", "\\langle", "\\rangle", "\\lfloor", "\\rfloor",
                                  "\\lceil", "\\rceil", "\\vert", "\\Vert", "\\lbrace", "\\rbrace"}


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    errors: tuple[str, ...] = ()


def strip_math_delimiters(latex: str) -> str:
    s = latex.strip()
    for left, right in (("$$", "$$"), ("$", "$"), ("\\[", "\\]"), ("\\(", "\\)")):
        if len(s) >= len(left) + len(right) and s.startswith(left) and s.endswith(right):
            return s[len(left): len(s) - len(right)].strip()
    return s


def validate_latex(latex: str | None) -> ValidationResult:
    if latex is None or not latex.strip():
        return ValidationResult(False, ("empty expression",))
    s = strip_math_delimiters(latex)
    if not s:
        return ValidationResult(False, ("empty expression",))
    errors: list[str] = []
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", s):
        errors.append("control character")
    bad = sorted({c for c in s if c in UNICODE_MATH})
    if bad:
        errors.append("unicode math symbol(s) not converted to LaTeX: " + "".join(bad))
    if re.search(r"[\ue000-\uf8ff\ufffd]", s):
        errors.append("private-use or replacement character")
    if "$" in s.replace("\\$", ""):
        errors.append("stray $ inside expression")
    _scan(s, errors)
    return ValidationResult(not errors, tuple(dict.fromkeys(errors)))


def _read_arg(s: str, i: int) -> tuple[int | None, str]:
    """Return (index after argument, content) for the argument starting at/after i."""
    n = len(s)
    while i < n and s[i] == " ":
        i += 1
    if i >= n:
        return None, ""
    if s[i] == "{":
        depth, j = 0, i
        while j < n:
            if s[j] == "\\":
                j += 2
                continue
            if s[j] == "{":
                depth += 1
            elif s[j] == "}":
                depth -= 1
                if depth == 0:
                    return j + 1, s[i + 1: j]
            j += 1
        return None, ""
    if s[i] == "}":
        return None, ""
    if s[i] == "\\":
        m = re.match(r"\\([A-Za-z]+|.)", s[i:])
        return (i + m.end(), m.group(0)) if m else (None, "")
    return i + 1, s[i]


def _is_group(s: str, i: int) -> bool:
    while i < len(s) and s[i] == " ":
        i += 1
    return i < len(s) and s[i] == "{"


def _scan(s: str, errors: list[str]) -> None:
    n = len(s)
    depth = 0
    left_right: list[str] = []
    envs: list[str] = []
    i = 0
    last_script = None
    while i < n:
        c = s[i]
        if c == "\\":
            if i + 1 >= n:
                errors.append("dangling backslash")
                return
            m = re.match(r"\\([A-Za-z]+\*?)", s[i:])
            if not m:  # escaped symbol such as \{ \, \% \\
                i += 2
                last_script = None
                continue
            name = m.group(1)
            j = i + m.end()
            base = name.rstrip("*")
            if base not in KNOWN and name not in KNOWN:
                errors.append(f"unknown command \\{name}")
            if name == "left" or name == "right":
                k = j
                while k < n and s[k] == " ":
                    k += 1
                tok = None
                if k < n:
                    tok = s[k] if s[k] != "\\" else (re.match(r"\\([A-Za-z]+|.)", s[k:]).group(0))
                if tok is None or tok not in DELIMITERS:
                    errors.append(f"\\{name} without valid delimiter")
                if name == "left":
                    left_right.append("l")
                elif not left_right:
                    errors.append("\\right without \\left")
                else:
                    left_right.pop()
                j = k + (len(tok) if tok else 0)
            elif name in ("begin", "end"):
                end, content = _read_arg(s, j)
                if end is None:
                    errors.append(f"\\{name} missing environment name")
                else:
                    if content not in ENVIRONMENTS:
                        errors.append(f"unsupported environment {content!r}")
                    if name == "begin":
                        envs.append(content)
                        if content == "array":
                            end2, _ = _read_arg(s, end)
                            end = end2 if end2 is not None else end
                    elif not envs or envs.pop() != content:
                        errors.append(f"mismatched \\end{{{content}}}")
                    j = end
            elif name in TWO_ARG:
                for _ in range(2):
                    end, content = _read_arg(s, j)
                    if end is None:
                        errors.append(f"\\{name} is missing an argument")
                        break
                    if content.strip() == "":
                        errors.append(f"\\{name} has an empty argument")
                    if _is_group(s, j):
                        _scan(content, errors)
                    j = end
            elif name in ONE_ARG:
                if name == "sqrt":
                    k = j
                    while k < n and s[k] == " ":
                        k += 1
                    if k < n and s[k] == "[":
                        close = s.find("]", k)
                        if close == -1:
                            errors.append("\\sqrt has unclosed [")
                            return
                        j = close + 1
                end, content = _read_arg(s, j)
                if end is None:
                    errors.append(f"\\{name} is missing an argument")
                else:
                    if content.strip() == "":
                        errors.append(f"\\{name} has an empty argument")
                    elif _is_group(s, j):
                        _scan(content, errors)
                    j = end
            i = j
            last_script = None
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth < 0:
                errors.append("unbalanced }")
                return
        elif c in "^_":
            if last_script == c:
                errors.append("double " + ("superscript" if c == "^" else "subscript"))
            end, content = _read_arg(s, i + 1)
            if end is None or (_is_group(s, i + 1) and content.strip() == ""):
                errors.append(f"{c} without argument")
                return
            if _is_group(s, i + 1):
                _scan(content, errors)
            last_script = c
            i = end
            continue
        if c != " ":
            last_script = None
        i += 1
    if depth != 0:
        errors.append("unbalanced {")
    if left_right:
        errors.append("\\left without \\right")
    if envs:
        errors.append(f"unclosed environment {envs[-1]!r}")
