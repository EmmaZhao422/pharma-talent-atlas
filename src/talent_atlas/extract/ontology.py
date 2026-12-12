"""Ontology matcher: modalities, skills/techniques and therapeutic areas.

Matching rules (see docs/methodology.md):

* patterns are regexes wrapped in word boundaries; ``cs:`` patterns are case-sensitive
  (acronyms such as ``ADC``, ``PK``, ``SAS`` would otherwise match ordinary words);
* matching runs on the *core* text (boilerplate removed) and, separately, on the title;
* a hit is discarded if it sits in a negated context in the same sentence
  ("no prior CAR-T experience required", "not involve", "excluding vaccines");
* a *modality* hit is discarded when it is only an item in a list of industries or a
  company-portfolio phrase: "experience in pharma, biotech or medical device sales",
  "the pharmaceutical or vaccine industry", "innovative medicines and vaccines". In the
  2026-12-12 judged sample 9 of 25 modality tags were wrong and every one was of this kind
  (or company "about us" text that the boilerplate filter had not removed).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

FACETS = ("modality", "skill", "therapeutic_area")
_NEGATION_RE = re.compile(
    r"\b(?:no|not|without|non|neither|nor|except|excluding|exclude[sd]?|isn't|aren't|"
    r"doesn't|does not|do not|don't|unrelated to)\b",
    re.I,
)
_NEG_WINDOW = 40  # characters before the hit that are searched for a negation cue
# "... pharmaceutical, biotech or <hit>", "... medicines and <hit>": the hit is one more item
# in a list that names industries or a whole portfolio, not what the job works on.
_LIST_LEAD_RE = re.compile(
    r"(?:pharmaceuticals?|pharma|bio-?tech(?:nology)?|bio-?pharma\w*|life[- ]sciences?|healthcare|health care|"
    r"medicines?|consumer(?: health\w*| goods)?|cpg|chemicals?|diagnostics?|nutrition\w*|"
    r"médicaments|Arzneimittel\w*|Medikamente\w*|medicamentos|medicinali|farmaci|geneesmiddelen)"
    r"(?:\s+(?:industry|industries|sector|products?|companies|company))?"
    r"(?:\s*(?:,|/|\bor\b|\band\b|&|\bet\b|\bund\b|\by\b|\be\b|\ben\b))+\s*"
    r"(?:(?:[A-Za-z-]+\s*){1,3}(?:\s*(?:,|/|\bor\b|\band\b|&))+\s*)?"
    r"(?:[A-Za-zÀ-ÿ-]+\s+){0,2}$",
    re.I,
)
# "<hit> industry", "<hit> sales experience", "<hit> companies": a sector, not a modality
_SECTOR_TAIL_RE = re.compile(
    r"\s*(?:,|/|\band/or\b|\bor\b|\band\b|&)?\s*(?:[A-Za-z-]+\s+){0,2}?"
    r"(?:industr(?:y|ies)|sectors?|compan(?:y|ies)|businesses|space|arena)\b",
    re.I,
)
_SENT_BREAK_RE = re.compile(r"[.!?;\n]")


@dataclass(frozen=True)
class Concept:
    facet: str
    concept_id: str
    label: str
    regex_ci: re.Pattern[str] | None
    regex_cs: re.Pattern[str] | None
    exclude: re.Pattern[str] | None = None  # a hit inside a match of this is not a hit


@dataclass(frozen=True)
class Hit:
    facet: str
    concept_id: str
    label: str
    count: int
    in_title: bool


def _compile(patterns: list[str], flags: int) -> re.Pattern[str] | None:
    if not patterns:
        return None
    joined = "|".join(f"(?:{p})" for p in patterns)
    return re.compile(rf"(?<![A-Za-z0-9])(?:{joined})(?![A-Za-z0-9])", flags)


class Ontology:
    def __init__(self, data: dict[str, Any]) -> None:
        self.concepts: list[Concept] = []
        for facet in FACETS:
            for cid, spec in (data.get(facet) or {}).items():
                pats = list(spec.get("patterns") or [])
                cs = [p[3:] for p in pats if p.startswith("cs:")]
                ci = [p for p in pats if not p.startswith("cs:")]
                excl = list(spec.get("exclude") or [])
                self.concepts.append(
                    Concept(
                        facet, cid, spec.get("label", cid), _compile(ci, re.I), _compile(cs, 0),
                        re.compile("|".join(f"(?:{p})" for p in excl), re.I) if excl else None,
                    )
                )

    @classmethod
    def load(cls, path: Path | str | None = None) -> Ontology:
        if path is None:
            text = resources.files("talent_atlas.resources").joinpath("ontology.yaml").read_text(
                encoding="utf-8"
            )
        else:
            text = Path(path).read_text(encoding="utf-8")
        return cls(yaml.safe_load(text))

    def labels(self) -> dict[tuple[str, str], str]:
        return {(c.facet, c.concept_id): c.label for c in self.concepts}

    def match(self, title: str, core_text: str) -> list[Hit]:
        """All concept hits for one posting (title + boilerplate-free description).

        The industry-list / company-blurb guards apply to description text only. A title is
        about the job: "Radioligand Therapies (RLT) Sales Specialist" is a radioligand role.
        """
        hits: list[Hit] = []
        for c in self.concepts:
            n_text = _count(c, core_text)
            n_title = _count(c, title, guards=False)
            if n_text or n_title:
                hits.append(Hit(c.facet, c.concept_id, c.label, n_text + n_title, n_title > 0))
        return hits


def is_negated(text: str, start: int) -> bool:
    """True if a negation cue precedes position ``start`` within the same sentence."""
    window = text[max(0, start - _NEG_WINDOW) : start]
    breaks = list(_SENT_BREAK_RE.finditer(window))
    if breaks:
        window = window[breaks[-1].end() :]
    return bool(_NEGATION_RE.search(window))


# A sentence that describes the whole company ("Our portfolio spans diagnostics, medical
# devices, nutritionals and branded generic medicines", "114,000 colleagues in 160 countries")
_COMPANY_BLURB_RE = re.compile(
    r"\b(?:our|a|its|the company'?s?) (?:broad |diverse |diversified |global )?portfolio\b|businesses and products|"
    r"(?:diverse|broad|wide) range of (?:healthcare )?products|is a (?:leading |global |diversified )+(?:healthcare|"
    r"health care|biopharma\w*|pharmaceutical|science and technology)\b|global healthcare leader|"
    r"\b(?:in|across) (?:more than|over|approximately|nearly|about) \d{2,3} countries|"
    r"\b\d{2,3},\d{3}\+? (?:colleagues|employees|people|associates)\b|\b(?:founded|established) in \d{4}\b",
    re.I,
)


def is_generic_mention(text: str, start: int, end: int) -> bool:
    """True if a modality term is only named as an industry / portfolio item."""
    before = text[max(0, start - 90) : start]
    brk = list(_SENT_BREAK_RE.finditer(before))
    if brk:
        before = before[brk[-1].end() :]
    if _LIST_LEAD_RE.search(before):
        return True
    if _SECTOR_TAIL_RE.match(text[end : end + 45]):
        return True
    # the sentence around the hit is a company self-description
    lo = max((m.end() for m in _SENT_BREAK_RE.finditer(text, max(0, start - 300), start)), default=max(0, start - 300))
    nxt = _SENT_BREAK_RE.search(text, end, end + 300)
    return bool(_COMPANY_BLURB_RE.search(text[lo : nxt.start() if nxt else end + 300]))


def _count(concept: Concept, text: str, guards: bool = True) -> int:
    if not text:
        return 0
    n = 0
    excluded = [x.span() for x in concept.exclude.finditer(text)] if concept.exclude else []
    for rx in (concept.regex_ci, concept.regex_cs):
        if rx is None:
            continue
        for m in rx.finditer(text):
            if is_negated(text, m.start()):
                continue
            if any(a <= m.start() and m.end() <= b for a, b in excluded):
                continue
            if guards and concept.facet == "modality" and is_generic_mention(text, m.start(), m.end()):
                continue
            n += 1
    return n


@lru_cache(maxsize=1)
def default_ontology() -> Ontology:
    return Ontology.load()
