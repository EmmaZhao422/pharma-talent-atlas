"""Degree and experience requirement parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Ordered from highest to lowest. Patterns are deliberately strict about punctuation/case
# so that "MS" (multiple sclerosis / mass spec) and "BA" (business analyst) rarely match.
_DEGREES: list[tuple[str, int, re.Pattern[str]]] = [
    ("doctorate", 4, re.compile(
        r"\bPh\.?\s?D\b\.?|\bD\.?Phil\b|\bdoctora(?:te|l degree)|\bdoctoral\b|\bSc\.?D\b", re.I)),
    ("md", 4, re.compile(r"\bM\.?D\.?(?=[\s,/)]|$)(?!\s?&)|\bmedical degree\b|\bMBBS\b|\bphysician\b")),
    ("pharmd", 4, re.compile(r"\bPharm\.?\s?D\b\.?", re.I)),
    ("dvm", 4, re.compile(r"\bD\.?V\.?M\b\.?|\bV\.?M\.?D\b\.?")),
    ("jd", 4, re.compile(r"\bJ\.?D\.?(?=[\s,/)]|$)|\bJuris Doctor\b|\blaw degree\b")),
    ("masters", 3, re.compile(
        r"\bmaster(?:'|’)?s?(?: degree| of science| of arts)?\b|\bM\.S\.?(?=[\s,/)]|$)|"
        r"\bMSc\b|\bM\.Sc\b\.?|\bMS degree\b|\bMS(?= (?:in|with|or|and|plus)\b)|(?<=[/ ])MS(?=[/,)])|"
        r"\bMBA\b|\bMPH\b|\bM\.?Eng\b", re.I)),
    ("bachelors", 2, re.compile(
        r"\bbachelor(?:'|’)?s?(?: degree| of science| of arts)?\b|\bB\.S\.?(?=[\s,/)]|$)|"
        r"\bBSc\b|\bB\.Sc\b\.?|\bB\.A\.?(?=[\s,/)]|$)|\bBS degree\b|\bBS(?= (?:in|with|or|and|plus)\b)|"
        r"\bBS/|\bBA/BS\b|\bundergraduate degree\b|\buniversity degree\b|\bcollege degree\b", re.I)),
    ("associate", 1, re.compile(r"\bassociate(?:'|’)?s? degree\b|\bA\.A\.S\.?\b", re.I)),
    ("high_school", 0, re.compile(r"\bhigh school\b|\bGED\b|\bsecondary school\b", re.I)),
]
DEGREE_LEVEL = {name: level for name, level, _ in _DEGREES}
# The masters/bachelors abbreviations must be upper-case to count ("ms" is not a degree).
_CASE_SENSITIVE_ABBR = re.compile(r"^(?:MS|BS|BA|M\.S\.?|B\.S\.?|B\.A\.?)$")

_NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15,
}
_NUM = r"(\d{1,2}|" + "|".join(_NUM_WORDS) + r")"
_YEARS_RE = re.compile(
    rf"(?:minimum (?:of )?|at least |over |more than )?{_NUM}\s*(\+|or more|plus)?"
    rf"(?:\s*(?:-|–|—|to)\s*{_NUM})?\s*\+?\s*(?:years?|yrs?)\b(?!['’]?\s*old)"
    r"(?=(?P<tail>[^.;\n]{0,80}))",
    re.I,
)
_EXPERIENCE_CUE = re.compile(r"experience|industry|post-?doc|relevant|related|in (?:a|the)|of ", re.I)


@dataclass
class Requirements:
    degrees: list[str] = field(default_factory=list)  # every degree level mentioned
    min_degree: str | None = None  # lowest degree mentioned (the usual entry bar)
    max_degree: str | None = None
    phd_mentioned: bool = False
    min_years: int | None = None  # smallest "N years of experience" figure
    max_years: int | None = None  # largest such figure


def _to_int(token: str) -> int:
    return int(token) if token.isdigit() else _NUM_WORDS[token.lower()]


def parse_requirements(text: str) -> Requirements:
    """Extract degree levels and years-of-experience figures from a description."""
    req = Requirements()
    if not text:
        return req
    found: list[str] = []
    for name, _level, rx in _DEGREES:
        for m in rx.finditer(text):
            token = m.group(0).strip()
            if _CASE_SENSITIVE_ABBR.match(token.upper()) and token != token.upper():
                continue  # "ms", "bs" in lower case are not degrees
            found.append(name)
            break
    academic = [d for d in found if d != "high_school" or len(found) == 1]
    req.degrees = found
    if academic:
        req.min_degree = min(academic, key=lambda d: DEGREE_LEVEL[d])
        req.max_degree = max(academic, key=lambda d: DEGREE_LEVEL[d])
    req.phd_mentioned = "doctorate" in found

    years: list[int] = []
    for m in _YEARS_RE.finditer(text):
        lo = _to_int(m.group(1))
        tail = m.group("tail") or ""
        head = text[max(0, m.start() - 30) : m.start()]
        if not (_EXPERIENCE_CUE.search(tail) or re.search(r"experience|minimum|least", head, re.I)):
            continue  # "5 years of data retention", "3-year program", ...
        if lo > 25:
            continue
        years.append(lo)
        if m.group(3):
            hi = _to_int(m.group(3))
            if lo < hi <= 30:
                years.append(hi)
    if years:
        req.min_years, req.max_years = min(years), max(years)
    return req
