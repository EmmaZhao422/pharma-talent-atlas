"""Two title-level flags that change what a count means (review round 2, 2026-12-14).

``segment``      Several covered career sites list a whole conglomerate: medical devices,
                 diagnostics, nutrition, crop science, electronics. ``segment`` says whether
                 a posting belongs to the pharmaceutical business: ``pharma``,
                 ``non_pharma`` or ``unclear``. Postings of companies that are not
                 conglomerates are ``pharma`` except plasma-donor-centre staff.
``is_evergreen`` "Talent community", "future opportunities", "expression of interest" and
                 similar standing requisitions are not openings; neither is a posting whose
                 employer-reported date is more than a year old.

Both are keyword rules on the title and the employer's own department label. They are
deliberately conservative (a posting is called ``non_pharma`` or evergreen only on positive
evidence) and have NOT been validated against labelled data; a posting at a conglomerate
that names no business in its title stays ``unclear`` and is kept by the pharma-only filter.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

SEGMENTS = ("pharma", "non_pharma", "unclear")


def _rx(*words: str) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(words) + r")(?![a-z0-9])", re.I)


# company -> (non-pharma evidence, pharma evidence); title and department are searched
_CONGLOMERATES: dict[str, tuple[re.Pattern[str], re.Pattern[str]]] = {
    "jnj": (
        _rx(r"medtech", r"surg(?:ery|ical)", r"vision", r"electrophysiology", r"orthop(?:a)?edics?",
            r"depuy", r"ethicon", r"biosense", r"abiomed", r"shockwave", r"ottava", r"monarch",
            r"robotics?", r"ultrasound", r"intracardiac", r"wound closure", r"biosurgery",
            r"heart recovery", r"circulatory restoration", r"cerenovus", r"trauma", r"spine",
            r"joint reconstruction", r"contact lens(?:es)?"),
        _rx(r"innovative medicine", r"pharmaceuticals?", r"oncology", r"immunology", r"h(?:a)?ematology",
            r"neuroscience", r"medical science liaison", r"lymphoid", r"myeloid", r"malignanc(?:y|ies)",
            r"dermatology", r"gastroenterology", r"biologics", r"drug (?:product|substance|discovery)",
            r"clinical pharmacology", r"discovery", r"car-?t", r"cell therapy", r"pulmonary hypertension",
            r"pre-?clinical"),
    ),
    "abbott": (
        _rx(r"nutrition(?:al)?", r"diagnostics?", r"electrophysiology", r"cardiac rhythm", r"crm",
            r"structural heart", r"vascular", r"endovascular", r"coronary", r"diabetes care",
            r"heart failure", r"neuromodulation", r"cardiomems", r"laao", r"tavi", r"leadless",
            r"point of care", r"core lab(?:oratory)?", r"sample processing", r"toxicology",
            r"freestyle", r"libre", r"ep", r"medical devices?", r"p(?:a)?ediatric", r"transfusion",
            r"clinical laboratory scientist", r"informatics", r"automation solutions"),
        _rx(r"epd", r"established pharma(?:ceuticals?)?", r"pharmaceuticals?",
            r"farmac[eê]uticos estabelecidos", r"medical representative", r"vaccines?"),
    ),
    "bayer": (
        _rx(r"crop(?: science)?", r"seeds?", r"semences", r"agronom\w*", r"breeding", r"corn", r"soy(?:bean)?s?",
            r"consumer health", r"field trials?", r"vegetables?", r"agricultur\w*", r"farm\w*", r"pflanzenschutz",
            r"greenhouse"),
        _rx(r"pharma\w*", r"oncology", r"cardiorenal", r"stroke", r"thrombosis", r"radiology", r"imaging",
            r"cell therapy", r"gene therapy", r"drug (?:product|substance|discovery)",
            r"medical science liaison", r"clinical", r"amyloidosis", r"neuroscience", r"ophthalmology",
            r"women'?s health", r"h(?:a)?emophilia", r"medical representative", r"cerebrovascular",
            r"pharmacovigilance"),
    ),
    "merck-kgaa": (
        _rx(r"electronics", r"semiconductors?", r"megasys", r"euv", r"life science", r"milliporesigma",
            r"sigma-?aldrich", r"process solutions", r"science (?:&|and) lab solutions", r"display",
            r"thin films?", r"surface solutions", r"delivery systems", r"specialty gas(?:es)?",
            r"bioreliance", r"lab water"),
        _rx(r"healthcare", r"oncology", r"fertility", r"neurology", r"immunology", r"rare tumou?rs?",
            r"medical science liaison", r"clinical", r"drug (?:product|substance|discovery|safety)",
            r"pharmacovigilance", r"pharmaziepraktikum", r"medical affairs", r"endocrinology",
            r"multiple sclerosis", r"patient"),
    ),
}
_DEPARTMENT_NON_PHARMA = _rx(r"medtech", r"diagnostics?", r"nutrition", r"crop science", r"electronics")
_DEPARTMENT_PHARMA = _rx(r"pharmaceuticals?", r"innovative medicine", r"healthcare")

CONGLOMERATE_SLUGS = tuple(sorted(_CONGLOMERATES))


def classify_segment(
    company: str, title: str | None, department: str | None = None, function: str | None = None
) -> str:
    """``pharma`` / ``non_pharma`` / ``unclear`` (see module docstring)."""
    if function == "donor_center":
        return "non_pharma"
    rules = _CONGLOMERATES.get(company)
    if rules is None:
        return "pharma"
    non_pharma, pharma = rules
    dept = department if isinstance(department, str) else ""
    if _DEPARTMENT_NON_PHARMA.search(dept):
        return "non_pharma"
    if _DEPARTMENT_PHARMA.search(dept):
        return "pharma"
    text = title if isinstance(title, str) else ""
    if non_pharma.search(text):
        return "non_pharma"
    if pharma.search(text):
        return "pharma"
    return "unclear"


_EVERGREEN_RE = re.compile(
    r"talent\s+(?:community|pool|pipeline|network|bank|leaders\s+pipeline)"
    r"|future\s+(?:opportunit(?:y|ies)|openings?)|opportunit[ée]s\s+futures"
    r"|expressions?\s+of\s+interest|general\s+application|speculative\s+application"
    r"|spontaneous\s+application|unsolicited\s+application|initiativbewerbung"
    r"|candidatures?\s+spontan[ée]es?|candidatura\s+espont[aâ]nea"
    r"|\(\s*pipeline\s*\)|[-–—]\s*pipeline\s*$|^\s*evergreen\b|\bevergreen\s+(?:req|requisition|posting)"
    r"|^\s*join\s+our\s+team\s*!?\s*$",
    re.I,
)
EVERGREEN_AGE_DAYS = 365


def evergreen_reason(
    title: str | None,
    posted_date: Any = None,
    posted_date_precision: str | None = None,
    last_seen: dt.date | None = None,
) -> str | None:
    """``"title"`` if the title names a standing requisition, ``"open_over_1y"`` if the
    employer's own (exact) posting date is more than a year before the day the posting was
    last seen, else ``None``. A drug "pipeline" in a title ("Pipeline Market Access") is not
    a talent pipeline and does not match."""
    if isinstance(title, str) and _EVERGREEN_RE.search(title):
        return "title"
    if isinstance(posted_date, str | dt.date) and posted_date and posted_date_precision == "exact" and last_seen is not None:
        try:
            posted = dt.date.fromisoformat(str(posted_date)[:10])
        except ValueError:
            return None
        if (last_seen - posted).days > EVERGREEN_AGE_DAYS:
            return "open_over_1y"
    return None
