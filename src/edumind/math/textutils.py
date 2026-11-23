"""Small text helpers for math retrieval: plain-language rendering and an optional BM25 tokenizer."""

from __future__ import annotations

import re

# French words for the symbols that appear in the extracted text (native or Vision).
_SYMBOLS = {
    "∫": "intégrale",
    "∑": "somme",
    "∏": "produit",
    "√": "racine carrée",
    "∞": "infini",
    "≤": "inférieur ou égal",
    "≥": "supérieur ou égal",
    "≠": "différent de",
    "≈": "environ égal",
    "→": "tend vers",
    "⇔": "équivaut à",
    "⇒": "implique",
    "∈": "appartient à",
    "∉": "n'appartient pas à",
    "∀": "pour tout",
    "∃": "il existe",
    "∪": "union",
    "∩": "intersection",
    "π": "pi",
    "θ": "thêta",
    "λ": "lambda",
    "μ": "mu",
    "α": "alpha",
    "β": "bêta",
    "γ": "gamma",
    "δ": "delta",
    "Δ": "delta",
    "ε": "epsilon",
    "σ": "sigma",
    "φ": "phi",
    "ω": "oméga",
}
_SCRIPT = re.compile(r"\^\{([^{}]*)\}|_\{([^{}]*)\}")
_WORDS = (
    (re.compile(r"\blim\b"), "limite"),
    (re.compile(r"\bln\b"), "logarithme népérien"),
    (re.compile(r"\bexp\b"), "exponentielle"),
    (re.compile(r"\bsin\b"), "sinus"),
    (re.compile(r"\bcos\b"), "cosinus"),
    (re.compile(r"\bdet\b"), "déterminant"),
)


def plain_language(text: str) -> str:
    """Spoken-style rendering of a formula line, used as extra searchable text (never replaces the line)."""
    out = _SCRIPT.sub(lambda m: f" puissance {m.group(1)} " if m.group(1) is not None else f" indice {m.group(2)} ", text)
    for symbol, word in _SYMBOLS.items():
        out = out.replace(symbol, f" {word} ")
    for pattern, word in _WORDS:
        out = pattern.sub(word, out)
    return re.sub(r"\s+", " ", out).strip()


def math_tokenize(text: str) -> list[str]:
    """BM25 tokens: the default word tokens plus the French word of every math symbol (opt-in tokenizer)."""
    lowered = text.lower()
    tokens = re.findall(r"\w+", lowered, flags=re.UNICODE)
    for symbol, word in _SYMBOLS.items():
        if symbol in text:
            tokens.extend(word.split())
    for match in _SCRIPT.finditer(lowered):
        tokens.append("puissance" if match.group(1) is not None else "indice")
    return tokens


def bm25_options(settings) -> dict:
    """Keyword arguments for BM25Retriever: the math tokenizer only when EDUMIND_BM25_TOKENIZER=math."""
    return {"tokenizer": math_tokenize} if getattr(settings, "bm25_tokenizer", "default") == "math" else {}
