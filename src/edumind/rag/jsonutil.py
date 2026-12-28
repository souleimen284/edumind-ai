"""Tolerant JSON parsing for model replies that contain LaTeX.

The Gemini provider asks for JSON, but a reply about mathematics often writes LaTeX with single
backslashes inside JSON strings: "\\sqrt" or "\\( x \\)" are invalid JSON escapes, and "\\frac",
"\\theta" or "\\right" are *valid* escapes (form feed, tab, carriage return) that silently corrupt the
formula. This repairs both before parsing, and never changes JSON that is already correct.
"""

import json
import re

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_COMMAND = re.compile(r"(?<!\\)\\([A-Za-z]+)")
_STRAY_BACKSLASH = re.compile(r'(?<!\\)\\(?!["\\/bfnrtu])')

LATEX_COMMANDS = frozenset("""
frac dfrac tfrac sqrt cdot cdots ldots dots times div pm mp leq geq le ge neq ne approx equiv sim propto
in notin ni subset subseteq supset supseteq cup cap setminus emptyset varnothing forall exists infty lim limsup
liminf sum prod int oint iint partial nabla vec overrightarrow overleftarrow overline underline hat bar tilde
widehat widetilde to rightarrow leftarrow Rightarrow Leftarrow leftrightarrow Leftrightarrow mapsto implies iff
left right big Big bigg Bigg text textbf mathrm mathbb mathcal mathbf mathit boldsymbol begin end pmatrix bmatrix
vmatrix matrix cases array binom choose alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota
kappa lambda mu nu xi pi rho sigma tau upsilon phi varphi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Phi
Psi Omega ln log exp sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh max min sup inf det dim ker deg
gcd mod pmod bmod quad qquad space hspace vspace newline tag label color boxed fbox phantom underbrace overbrace
stackrel atop not neg land lor wedge vee angle perp parallel triangle circ bullet star ast oplus otimes odot
lfloor rfloor lceil rceil langle rangle mid vert Vert lbrace rbrace Re Im ell hbar prime degree therefore because
tbinom displaystyle textstyle limits nolimits
""".split())


def _escape_latex_commands(text: str) -> str:
    return _COMMAND.sub(lambda m: "\\\\" + m.group(1) if m.group(1) in LATEX_COMMANDS else m.group(0), text)


_MATH = re.compile(r"\$\$.+?\$\$|\$[^$]+?\$|\\\(.+?\\\)|\\\[.+?\\\]", re.DOTALL)
# Names that are never plain words or products of variables inside a formula.
_BARE_COMMAND = re.compile(
    r"(?<![\\A-Za-z])(d?frac|sqrt|overrightarrow|mathbb|mathrm|vec(?=\{)|infty|times|cdot|leq|geq|neq|approx|"
    r"[Rr]ightarrow|Leftrightarrow|int|sum|lim|sin|cos|tan|ln|log|exp|"
    r"alpha|beta|[Gg]amma|[Dd]elta|varepsilon|epsilon|[Tt]heta|[Ll]ambda|mu|pi|rho|[Ss]igma|tau|varphi|[Pp]hi|[Pp]si|[Oo]mega)"
    r"(?![A-Za-z])")


def repair_latex(text: str) -> str:
    """Put back the backslashes some models drop in JSON mode: "$Delta<0$", "$sqrt{x}$". Only touches formulas,
    and removes the lone backslashes the same models leave at the end of text lines."""
    parts, end = [], 0
    for match in _MATH.finditer(text):
        parts.append(re.sub(r"(?<!\\)\\[ \t]*(?=\n|$)", "", text[end:match.start()]))
        parts.append(_BARE_COMMAND.sub(r"\\\1", match.group(0)))
        end = match.end()
    parts.append(re.sub(r"(?<!\\)\\[ \t]*(?=\n|$)", "", text[end:]))
    return "".join(parts)


def loads_lenient(raw: str):
    text = _FENCE.sub("", raw.strip())
    repaired = _escape_latex_commands(text)
    try:
        return json.loads(repaired)
    except json.JSONDecodeError as error:
        try:
            return json.loads(_STRAY_BACKSLASH.sub(r"\\\\", repaired))
        except json.JSONDecodeError:
            raise error from None
