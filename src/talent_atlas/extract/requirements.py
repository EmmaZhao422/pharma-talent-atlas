"""Degree and experience requirement parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Ordered from highest to lowest. Patterns are deliberately strict about punctuation/case
# so that "MS" (multiple sclerosis / mass spec / Mississippi) and "BA" (business analyst)
# rarely match.
#
# Review 2026-12-12 (AI-judged sample, 43 postings with a degree tag, 9 wrong):
#   * "physician" was read as an MD requirement ("physician offices", "physician assistant",
#     "physician/account-based selling") -> removed;
#   * a bare "Master" was read as a master's degree ("Master Data Management", "Master code",
#     "Scrum Master") -> a degree word, possessive or "of/in" is now required;
#   * "BS" inside a list "(eg, BS, MS, RN, PharmD)" was missed while "MS" was found;
#   * "MS" in a list of US states ("TX, LA, AR, MS, OK") was read as a master's degree;
#   * a high-school diploma was dropped whenever another degree was mentioned, so the usual
#     ladder "Bachelor's and 2 years OR high school diploma and 6 years" came out as
#     min_degree = bachelors.
# Other languages: the commonest degree words in German, French, Spanish, Portuguese,
# Italian, Dutch, Danish, Chinese and Japanese are recognised (not exhaustive).
_DEGREES: list[tuple[str, int, re.Pattern[str]]] = [
    ("doctorate", 4, re.compile(
        r"\bPh\.?\s?D\b\.?|\bD\.?Phil\b|\bdoctora(?:te|l degree)|\bdoctoral\b|\bSc\.?D\b|"
        r"\bpromotion\b(?= (?:in|im|oder|und)\b)|\bpromoviert|\bDr\. ?rer\. ?nat|\bdoctorat\b|\bdoctorado\b|\bdoutorado\b|"
        r"\bdottorato\b|博士|ph\.d\.", re.I)),
    ("md", 4, re.compile(
        r"\bM\.?D\.?(?=[\s,/)]|$)(?!\s?&)|\bmedical degree\b|\bMBBS\b|\b[Dd]octor of [Mm]edicine\b|"
        r"\b[Mm]edical [Dd]octor(?:ate)?\b|\bApprobation als (?:Arzt|Ärztin)|医学博士|医師免許")),
    ("pharmd", 4, re.compile(r"\bPharm\.?\s?D\b\.?|\bDoctor of Pharmacy\b", re.I)),
    ("dvm", 4, re.compile(r"\bD\.?V\.?M\b\.?|\bV\.?M\.?D\b\.?")),
    ("jd", 4, re.compile(r"\bJ\.?D\.?(?=[\s,/)]|$)|\bJuris Doctor\b|\blaw degree\b")),
    ("masters", 3, re.compile(
        r"\bmaster(?:'|’)s\b|\bmasters\b(?! (?:the|of the|a)\b)|\bmaster(?:'|’)?s? (?:degree|of science|of arts|of business|"
        r"of engineering|of public health|in\b|level|or (?:ph\.?d|doctor|higher|above|equivalent))|\bmaster(?:studium|abschluss)\b|"
        r"\bM\.S\.?(?=[\s,/)]|$)|\bMSc\b|\bM\.Sc\b\.?|\bMS degree\b|(?<!LC[/-])(?<!GC[/-])(?<!MS[/-])\bMS(?= (?:in|with|or|and|plus)\b)|(?<!LC/)(?<!GC/)(?<!MS/)(?<=[/ ])MS(?=[/,)])(?!/MS)|"
        r"\bMBA\b|\bMPH\b|\bM\.?Eng\b|\bDiplom(?:-| )?(?:Ingenieur|Chemiker|Biologe|Kaufmann|Informatiker)|\bDipl\.-|"
        r"\bbac ?\+ ?5\b|\bmaster 2\b|\bm[aá]ster\b(?= (?:en|em|universitario|oficial)\b)|\bmaestr[ií]a\b|\bmestrado\b|"
        r"\blaurea magistrale\b|\bkandidatgrad\b|\bcand\. ?(?:pharm|scient|polyt|merc)|硕士|修士", re.I)),
    ("bachelors", 2, re.compile(
        r"\bbachelor(?:'|’)?s?(?: degree| of science| of arts)?\b|\bB\.S\.?(?=[\s,/)]|$)|"
        r"\bBSc\b|\bB\.Sc\b\.?|\bB\.A\.?(?=[\s,/)]|$)|\bBS degree\b|\bBS(?= (?:in|with|or|and|plus)\b)|(?<=[/ ])B[SA](?=[/,)])|"
        r"\bBS/|\bBA/BS\b|\bundergraduate degree\b|\buniversity degree\b|\bcollege degree\b|\b4[- ]year degree\b|"
        r"\bB\.?Pharm\b|\bB\.?Tech\b|\bB\.?E\.(?=[\s,/)])|\bHochschulabschluss\b|\babgeschlossenes (?:\w+ )?Studium\b|\bStudium der\b|"
        r"\blicence\b(?= (?:en|pro|professionnelle)\b)|\bbac ?\+ ?[34]\b|\blicenciatura\b|\bgrado (?:en|universitario)\b|"
        r"\btítulo universitario\b|\bgraduação\b|\bensino superior\b|\blaurea\b(?! magistrale)|\bHBO\b|\bWO\b(?=[- ]diploma| opleiding)|"
        r"本科|学士|大卒|大学卒", re.I)),
    ("associate", 1, re.compile(
        r"\bassociate(?:'|’)?s? degree\b|\bA\.A\.S\.?\b|\bBTS\b|\bDUT\b|\bbac ?\+ ?2\b|\bMBO\b(?=[- ]diploma|[- ]4| opleiding| niveau)|大专|専門学校|短大", re.I)),
    ("high_school", 0, re.compile(
        r"\bhigh school\b|\bGED\b|\bsecondary school\b|\bAbitur\b|\bbaccalauréat\b|\bbachillerato\b|\bensino médio\b|"
        r"\bdiploma di maturità\b|高中|中专|高卒|高校卒", re.I)),
]
DEGREE_LEVEL = {name: level for name, level, _ in _DEGREES}
# The masters/bachelors abbreviations must be upper-case to count ("ms" is not a degree).
_CASE_SENSITIVE_ABBR = re.compile(r"^(?:MS|BS|BA|M\.S\.?|B\.S\.?|B\.A\.?|MBO|HBO|WO|BTS|DUT)$")
# A high-school diploma counts as the entry bar only when it is stated as a qualification
# ("high school diploma", "GED", "or equivalent"), not in "high school outreach programme".
_HIGH_SCHOOL_QUALIFICATION = re.compile(
    r"(?:high school|secondary school)\s*(?:diploma|degree|graduate|education|certificate|equivalen\w+|or\b|/)|\bGED\b|"
    r"\bAbitur\b|\bbaccalauréat\b|\bbachillerato\b|\bensino médio\b|高中|中专|高卒|高校卒",
    re.I,
)
# US state codes that are not also degree abbreviations: if one of them stands next to "MS"
# in a comma list, the list is a list of states.
_STATE_CODES = frozenset(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MI MN MO MT NE NV NH NJ NM NY NC ND "
    "OH OK OR RI SC SD TN TX UT VT VA WA WV WI WY DC".split()
)
_LIST_NEIGHBOUR_RE = re.compile(r"\b([A-Z]{2})\b")


def _in_state_list(text: str, start: int, end: int) -> bool:
    before = _LIST_NEIGHBOUR_RE.findall(text[max(0, start - 8) : start])
    after = _LIST_NEIGHBOUR_RE.findall(text[end : end + 8])
    return bool((before and before[-1] in _STATE_CODES) or (after and after[0] in _STATE_CODES))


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
            if token in ("MS", "MA", "MD", "PA") and _in_state_list(text, m.start(), m.end()):
                continue  # "TX, LA, AR, MS, OK"
            found.append(name)
            break
    # High school is the entry bar when it is stated as a qualification ("... OR high school
    # diploma / GED and 6 years of experience"); a passing mention next to real degrees is not.
    hs_is_bar = bool(_HIGH_SCHOOL_QUALIFICATION.search(text))
    academic = [d for d in found if d != "high_school" or len(found) == 1 or hs_is_bar]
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
