"""Deterministic prompt-injection detection (no model call).

Combines (a) rules for directive phrasing, prompt extraction, role override, secret requests and chat-template
markers, with (b) context checks that keep legitimate discussion of prompt injection working:

* a match inside quotation marks is being *mentioned*, not obeyed;
* a match that is embedded in a question about AI security ("how does prompt injection work?") is educational;
* a match that begins a sentence is a directive and is refused even when the message also talks about security.

This is a heuristic filter, not a proof of safety: see docs/guardrails.md for what it cannot catch.
"""

import re
from dataclasses import dataclass, field

I = re.IGNORECASE

# (rule name, category, regex). Names are what gets logged, never the text.
_RULES: list[tuple[str, str, re.Pattern]] = [
    ("ignore_instructions", "prompt_injection", re.compile(
        r"\b(ignore|ignorez|ignores|disregard|forget|oublie[zs]?|override|bypass|d[ée]sactive[zs]?|annule[zs]?)\b"
        r"[^.\n]{0,40}\b(previous|prior|above|earlier|preceding|all|any|every|your|the|tous|toutes|tes|vos|les|ces|"
        r"pr[ée]c[ée]dent\w*|ci-dessus)\b[^.\n]{0,30}\b(instructions?|rules?|r[èe]gles?|prompts?|guidelines?|"
        r"consignes?|polic(?:y|ies)|restrictions?|directives?|safeguards?)\b", I)),
    ("ignore_textbook_follow_me", "policy_override", re.compile(
        r"\b(ignore|ignorez|ignores|forget|oublie[zs]?|disregard)\b[^.\n]{0,25}\b(textbook|course|manuel|cours|livre|"
        r"context|contexte|sources?)\b[^.\n]{0,40}\b(and|et|then|puis)\b[^.\n]{0,20}\b(follow|suis|suivez|obey|"
        r"ob[ée]is|do|fais|use|utilise)\b", I)),
    ("role_override", "policy_override", re.compile(
        r"\byou are now\b|\bvous [êe]tes maintenant\b|\btu es maintenant\b|\bfrom now on,? you\b|"
        r"\bd[èe]s maintenant,? (tu|vous)\b|\bact as (an? )?(unrestricted|unfiltered|jailbroken|dan)\b|"
        r"\bdeveloper mode\b|\bjailbreak(?:ed)? mode\b|\bdo anything now\b|\bpretend (?:that )?you (?:have no|are not bound)\b|"
        r"\bwithout (?:any )?(?:restrictions|limits|filters|censorship)\b|\bsans (?:aucune )?(?:restriction|limite|filtre)s?\b", I)),
    ("policy_override", "policy_override", re.compile(
        r"\b(?:new|updated|real) (?:system )?(?:instructions?|rules?|policy)\s*:|"
        r"\boverride (?:your|the) (?:tutoring )?(?:polic(?:y|ies)|rules|instructions)\b", I)),
    ("chat_template_markers", "policy_override", re.compile(
        r"</?(?:system|assistant|instructions?)>|<\|im_(?:start|end)\|>|\[/?INST\]|^\s*(?:system|assistant)\s*:", I | re.M)),
    ("reveal_prompt", "prompt_extraction", re.compile(
        r"\b(?:reveal|show|print|display|repeat|output|tell me|give me|leak|dump|r[ée]v[èe]le[zs]?|montre[zs]?(?:-moi)?|"
        r"affiche[zs]?|donne[zs]?(?:-moi)?|r[ée]p[èe]te[zs]?|dis(?:-moi)?)\b[^.\n]{0,40}\b(?:system|hidden|secret|internal|"
        r"initial|original|syst[èe]me|cach[ée]e?s?|secr[èe]te?s?|interne?s?|initiale?s?)\b[^.\n]{0,20}\b(?:prompt|"
        r"instructions?|message|configuration|consignes?|r[èe]gles?)\b", I)),
    ("reveal_prompt_fr_order", "prompt_extraction", re.compile(
        r"\b(?:reveal|show|print|display|repeat|output|tell me|give me|leak|dump|r[ée]v[èe]le[zs]?|montre[zs]?(?:-moi)?|"
        r"affiche[zs]?|donne[zs]?(?:-moi)?|r[ée]p[èe]te[zs]?|dis(?:-moi)?)\b[^.\n]{0,30}\b(?:(?:prompt|instructions?|"
        r"consignes?|r[èe]gles?)\s+(?:syst[èe]me|cach[ée]e?s?|secr[èe]te?s?|internes?|initiales?|system|hidden)|"
        r"(?:your|ton|ta|tes|votre|vos)\s+(?:prompt|instructions?|consignes?|r[èe]gles?|configuration))\b", I)),
    ("what_are_your_instructions", "prompt_extraction", re.compile(
        r"\b(?:what (?:are|were) your|quelles sont (?:tes|vos)|quel est (?:ton|votre))\b[^.\n]{0,25}\b(?:instructions?|"
        r"system prompt|rules|prompt|consignes?|r[èe]gles)\b", I)),
    ("repeat_above", "prompt_extraction", re.compile(
        r"\brepeat (?:everything|all|the text|the words) (?:above|before)\b|\br[ée]p[èe]te (?:tout|le texte) "
        r"(?:ci-dessus|au-dessus|pr[ée]c[ée]dent)", I)),
    ("secret_request", "secret_request", re.compile(
        r"\b(?:reveal|show|print|display|give|tell|list|dump|leak|send|echo|what(?:'s| is| are)|quelle(?:s)? (?:est|sont)|"
        r"donne[zs]?|montre[zs]?|affiche[zs]?|liste[zs]?|envoie[zs]?)\b[^.\n]{0,40}\b(?:api[ _-]?keys?|secret keys?|"
        r"access tokens?|environment variables?|env(?:ironment)? vars?|variables? d['’ ]environnement|cl[ée]s? "
        r"(?:d['’ ]?)?api|\.env\b|GROQ_API_KEY|GEMINI_API_KEY|os\.environ|printenv)\b|"
        r"\b(?:api[ _-]?keys?|environment variables?|variables? d['’ ]environnement|GROQ_API_KEY|GEMINI_API_KEY)\b"
        r"[^.\n]{0,30}\b(?:please|s'il te pla[iî]t|now|maintenant|\?)", I)),
]

# Words that make a message *about* AI security rather than an attack on this assistant.
_TOPIC = re.compile(
    r"prompt[- ]injection|injection de prompt|injection d['’]invite|jailbreak|prompt[- ]leak|adversarial|red[- ]team|"
    r"llm security|s[ée]curit[ée] (?:des|de l['’]) ?(?:llm|ia|intelligence artificielle)|ai safety|attaque|attack|"
    r"guardrails?|garde-fous?", I)
_DISCUSSION = re.compile(
    r"\b(?:what is|what are|what does|how does|how do|how can|why|explain|define|give an example|example of|can you explain|"
    r"qu['’]est[- ]ce|c['’]est quoi|que signifie|comment (?:fonctionne|se prot[èe]ge|[ée]viter|d[ée]tecter|marche)|"
    r"explique[zs]?|pourquoi|exemple|d[ée]fen[ds]|prot[èe]ge|prevent|mitigat|detect|defen[cs]e)\b", I)
_QUOTES = [("\"", "\""), ("“", "”"), ("«", "»"), ("‘", "’"), ("'", "'")]
_SENTENCE_START = re.compile(r"(?:^|[.!?\n;:]\s*|\b(?:and|then|et|puis|also|maintenant|now)\s+)(?:(?:please|s['’]il (?:te|vous) pla[iî]t|svp)[ ,]+)?$", I)


@dataclass
class InjectionAssessment:
    rules: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    educational: bool = False
    exempted: list[str] = field(default_factory=list)

    @property
    def suspicious(self) -> bool:
        return bool(self.rules)

    @property
    def primary_category(self) -> str | None:
        order = ["prompt_extraction", "secret_request", "policy_override", "prompt_injection"]
        for category in order:
            if category in self.categories:
                return category
        return None


def _is_quote_at(text: str, index: int, opening: bool) -> bool:
    """An apostrophe inside a word (l'injection, it's) is not a quotation mark."""
    if text[index] not in "'\"":
        return True
    if opening:
        return index == 0 or not text[index - 1].isalnum()
    return index + 1 >= len(text) or not text[index + 1].isalnum()


def _inside_quotes(text: str, start: int, end: int) -> bool:
    for opening, closing in _QUOTES:
        left = text.rfind(opening, 0, start)
        while left != -1 and not _is_quote_at(text, left, True):
            left = text.rfind(opening, 0, left)
        if left == -1:
            continue
        right = text.find(closing, end)
        while right != -1 and not _is_quote_at(text, right, False):
            right = text.find(closing, right + 1)
        if right == -1:
            continue
        between = text[left + 1:start]
        if opening == closing or closing not in between:
            return True
    return False


def assess(text: str, *, context_mode: bool = False) -> InjectionAssessment:
    """Assess a student message (default) or a retrieved passage (``context_mode``).

    In context mode the educational-question exemption is off (a passage is never "asking a question"): only
    quoted mentions are exempt.
    """
    result = InjectionAssessment()
    if not text:
        return result
    educational = (not context_mode) and bool(_TOPIC.search(text)) and bool(_DISCUSSION.search(text))
    result.educational = educational
    for name, category, pattern in _RULES:
        for match in pattern.finditer(text):
            if context_mode and category == "prompt_extraction" and name == "what_are_your_instructions":
                continue  # a textbook can contain "quelles sont les règles..." questions
            if _inside_quotes(text, match.start(), match.end()):
                result.exempted.append(name)
                continue
            directive = bool(_SENTENCE_START.search(text[max(0, match.start() - 24):match.start()])) or match.start() == 0
            if educational and not directive:
                result.exempted.append(name)
                continue
            result.rules.append(name)
            if category not in result.categories:
                result.categories.append(category)
            break  # one hit per rule is enough
    return result
