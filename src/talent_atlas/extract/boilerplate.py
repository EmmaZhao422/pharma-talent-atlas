"""Boilerplate removal.

Job descriptions carry large blocks that say nothing about the job: company "about us"
text, EEO statements, benefits, accommodation and privacy notices. Left in, they make every
AbbVie posting "mention" oncology and immunology. Two complementary filters:

1. **Corpus filter**: a paragraph that recurs (after normalisation) in a large share of a
   company's *distinct* descriptions is boilerplate for that company.

   A second, *strict* set adds paragraphs that recur under many different kinds of job
   (distinct two-word title stems): benefit lists, "connect with us on Facebook", regional
   "About Abbott in Ireland" blocks sit in a few percent of a company's postings, far below
   the 20% bar, but under dozens of unrelated titles, whereas the duties of a job that is
   advertised in 200 territories recur under one stem only. The strict set is used for the
   **term statistics** (distinctive terms, topics, function model), where template residue
   is the main source of noise. It is deliberately *not* used for concept tagging: a site or
   programme description ("our radioligand therapy plant in ...") also recurs under many
   titles and is exactly what makes a QA posting there a radioligand posting.
2. **Pattern filter**: a short list of generic EEO / benefits / legal markers, for
   companies with too few postings for the corpus filter to work.

Pay-transparency paragraphs are kept separately (returned by ``split``) because the salary
parser needs them even though they are legal boilerplate.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from talent_atlas.textutil import paragraphs, sha256_hex

_NORM_RE = re.compile(r"[^a-z]+")
_GENERIC_RE = re.compile(
    r"equal (?:employment )?opportunity|affirmative action|without regard to (?:race|sex|age)|"
    r"race, colou?r, religion|protected veteran|reasonable accommodations?|e-verify|"
    r"right to work|background checks?|drug[- ]free workplace|recruitment (?:fraud|agenc)|"
    r"unsolicited (?:resumes|cvs|assistance)|search firms?|privacy (?:notice|policy|statement)|"
    r"401\s?\(k\)|medical, dental|paid time off|parental leave|tuition reimbursement|"
    r"benefits (?:package|include|program)|eligible to participate|"
    r"pay transparency|we are an equal|accommodation request",
    re.I,
)
_PAY_RE = re.compile(
    r"(?:salary|pay|compensation|wage|hourly|base)\b[^\n]{0,200}?(?:[$€£]|\b(?:USD|EUR|GBP|CHF|DKK|CAD)\b)\s?\d|"
    r"(?:[$€£]|\b(?:USD|EUR|GBP|CHF|DKK|CAD)\b)\s?\d[\d,.]*\s?[kK]?\s*(?:-|–|—|to)\s*(?:[$€£]|USD|EUR|GBP|CHF|DKK|CAD)?\s?\d|"
    r"\d[\d.,]*\s?(?:DKK|CHF|EUR|USD|GBP)\s+(?:-|–|to)\s+\d",
    re.I,
)


def _norm(paragraph: str) -> str:
    return _NORM_RE.sub(" ", paragraph.lower()).strip()


def paragraph_key(paragraph: str) -> str:
    """Normalised identity of a paragraph (letters only, so numbers/req ids do not matter)."""
    return sha256_hex(_norm(paragraph))[:16]


@dataclass
class BoilerplateModel:
    """Per-company set of boilerplate paragraph keys."""

    keys: set[str]
    n_docs: int
    strict_keys: frozenset[str] = frozenset()  # additionally removed by split(strict=True)

    def split(self, text: str, strict: bool = False) -> tuple[str, str, float]:
        """Return ``(core_text, pay_text, boilerplate_share)`` for one description.

        ``boilerplate_share`` is the fraction of characters classified as boilerplate.
        ``strict`` also removes paragraphs that recur across many kinds of job.
        """
        keys = self.keys | self.strict_keys if strict else self.keys
        core: list[str] = []
        pay: list[str] = []
        boiler_chars = 0
        total_chars = 0
        for para in paragraphs(text):
            total_chars += len(para)
            is_pay = bool(_PAY_RE.search(para))
            if is_pay:
                pay.append(para)
            if paragraph_key(para) in keys or (_GENERIC_RE.search(para) and len(para) > 40):
                boiler_chars += len(para)
            elif not is_pay or len(para) > 600:
                core.append(para)
        share = boiler_chars / total_chars if total_chars else 0.0
        return "\n\n".join(core), "\n\n".join(pay), share


def title_stem(title: str) -> str:
    """First two words of a title, lower-cased, letters only: a crude "kind of job" key
    ("Specialty Representative, Migraine - Fayetteville" -> "specialty representative")."""
    return " ".join(_NORM_RE.sub(" ", (title or "").lower()).split()[:2])


def fit_boilerplate(
    texts: list[str],
    min_docs: int = 5,
    min_share: float = 0.2,
    min_len: int = 40,
    *,
    stems: list[set[str]] | None = None,
    min_stems: int = 8,
    min_stem_share: float = 0.04,
) -> BoilerplateModel:
    """Learn a company's boilerplate paragraphs from its distinct description texts.

    A paragraph is boilerplate if it occurs in at least ``max(min_docs, min_share * N)``
    of the ``N`` distinct descriptions. When ``stems`` gives the title stems each text is
    posted under, paragraphs found under at least ``max(min_stems, min_stem_share * S)`` of
    the company's ``S`` distinct title stems form the *strict* set. Short paragraphs (< ``min_len`` characters, e.g. section
    headings such as "Qualifications") are never learned as boilerplate.
    """
    df: Counter[str] = Counter()
    by_stem: dict[str, set[str]] = {}
    all_stems: set[str] = set()
    for i, text in enumerate(texts):
        seen = {paragraph_key(p) for p in paragraphs(text) if len(p) >= min_len}
        df.update(seen)
        if stems is not None:
            all_stems |= stems[i]
            for k in seen:
                by_stem.setdefault(k, set()).update(stems[i])
    threshold = max(min_docs, min_share * len(texts))
    keys = {k for k, n in df.items() if n >= threshold}
    strict: set[str] = set()
    if stems is not None and all_stems:
        stem_threshold = max(min_stems, min_stem_share * len(all_stems))
        strict = {k for k, st in by_stem.items() if len(st) >= stem_threshold and df[k] >= min_docs} - keys
    return BoilerplateModel(keys=keys, n_docs=len(texts), strict_keys=frozenset(strict))
