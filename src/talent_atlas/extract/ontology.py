"""Ontology matcher: modalities, skills/techniques and therapeutic areas.

Matching rules (see docs/methodology.md):

* patterns are regexes wrapped in word boundaries; ``cs:`` patterns are case-sensitive
  (acronyms such as ``ADC``, ``PK``, ``SAS`` would otherwise match ordinary words);
* matching runs on the *core* text (boilerplate removed) and, separately, on the title;
* a hit is discarded if it sits in a negated context in the same sentence
  ("no prior CAR-T experience required", "not involve", "excluding vaccines").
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
_SENT_BREAK_RE = re.compile(r"[.!?;\n]")


@dataclass(frozen=True)
class Concept:
    facet: str
    concept_id: str
    label: str
    regex_ci: re.Pattern[str] | None
    regex_cs: re.Pattern[str] | None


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
                self.concepts.append(
                    Concept(facet, cid, spec.get("label", cid), _compile(ci, re.I), _compile(cs, 0))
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
        """All concept hits for one posting (title + boilerplate-free description)."""
        hits: list[Hit] = []
        for c in self.concepts:
            n_text = _count(c, core_text)
            n_title = _count(c, title)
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


def _count(concept: Concept, text: str) -> int:
    if not text:
        return 0
    n = 0
    for rx in (concept.regex_ci, concept.regex_cs):
        if rx is None:
            continue
        for m in rx.finditer(text):
            if not is_negated(text, m.start()):
                n += 1
    return n


@lru_cache(maxsize=1)
def default_ontology() -> Ontology:
    return Ontology.load()
