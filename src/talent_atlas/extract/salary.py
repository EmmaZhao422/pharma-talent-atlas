"""Salary range parsing from pay-transparency text.

Handles the common disclosed forms::

    $120,000 - $150,000        $120K–$150K           USD 120,000 to 150,000
    $45.50 - $60.25 per hour   €65,000 – €80,000     570.200 DKK to 838.100 DKK
    Structured pay range: USD 90000 - 120000 per year.   (from JSON-LD baseSalary)

Only *ranges* are parsed (two amounts), which avoids most false positives such as
"$1,000 sign-on bonus" or "a $50 billion company". Hourly ranges are annualised with
2,080 hours for comparison (flagged by ``period``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_CUR_SYMBOL = {"$": "USD", "€": "EUR", "£": "GBP"}
_CUR_CODES = ("USD", "CAD", "EUR", "GBP", "CHF", "DKK", "SEK", "JPY", "AUD", "SGD")
_CUR = r"(?P<cur{n}>[$€£]|(?:US|CA|AU|C|A)\$|" + "|".join(_CUR_CODES) + r")"
_AMT = r"(?P<amt{n}>\d{{1,3}}(?:[,.\s]\d{{3}})+(?:[.,]\d{{1,2}})?|\d+(?:[.,]\d{{1,2}})?)\s?(?P<k{n}>[kK])?"
_RANGE_RE = re.compile(
    r"(?:" + _CUR.format(n=1) + r"\s?)?" + _AMT.format(n=1)
    + r"(?:\s?" + _CUR.format(n=2) + r")?"
    + r"\s*(?:-|–|—|to|and|through)\s*"
    + r"(?:" + _CUR.format(n=3) + r"\s?)?" + _AMT.format(n=2)
    + r"(?:\s?" + _CUR.format(n=4) + r")?"
    + r"(?P<tail>[^.\n]{0,60})",
    re.I,
)
_HOURLY_RE = re.compile(r"per hour|/\s?h(?:ou)?r|hourly|an hour", re.I)
_MONTHLY_RE = re.compile(r"per month|/\s?mo(?:nth)?|monthly", re.I)
_BAD_CONTEXT_RE = re.compile(
    r"bonus of|sign-?on|relocation|revenue|billion|million|employees|patients|countries", re.I
)
_PAY_CUE_RE = re.compile(
    r"salary|pay|compensation|wage|base|rate|range|hourly|annual|earn|remuneration", re.I
)
HOURS_PER_YEAR = 2080
# Upper plausibility bound on an annualised salary, by currency (rejects "$160,000,000 -
# $190,000,000 facility" style figures that happen to sit near the word "pay").
_MAX_ANNUAL = {"JPY": 200_000_000, "DKK": 20_000_000, "SEK": 20_000_000}
_DEFAULT_MAX_ANNUAL = 3_000_000


@dataclass(frozen=True)
class SalaryRange:
    minimum: float
    maximum: float
    currency: str
    period: str  # year / hour / month
    annual_min: float
    annual_max: float
    source_text: str


def _to_number(raw: str, k: str | None) -> float:
    s = raw.replace(" ", "")
    # decide whether the last separator is a decimal point: 2 digits after it => decimals
    m = re.search(r"[.,](\d{1,2})$", s)
    decimals = ""
    if m and not re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", s):
        decimals = m.group(1)
        s = s[: m.start()]
    value = float(re.sub(r"[.,]", "", s) + ("." + decimals if decimals else ""))
    return value * 1000 if k else value


def _currency(*tokens: str | None) -> str | None:
    for t in tokens:
        if not t:
            continue
        t = t.upper()
        if t in _CUR_SYMBOL:
            return _CUR_SYMBOL[t]
        if t in ("US$",):
            return "USD"
        if t in ("CA$", "C$"):
            return "CAD"
        if t in ("AU$", "A$"):
            return "AUD"
        if t in _CUR_CODES:
            return t
    return None


def parse_salary(text: str) -> SalaryRange | None:
    """Return the first plausible disclosed pay range in ``text``, or ``None``."""
    if not text:
        return None
    for m in _RANGE_RE.finditer(text):
        currency = _currency(m.group("cur1"), m.group("cur2"), m.group("cur3"), m.group("cur4"))
        if currency is None:
            continue
        lo = _to_number(m.group("amt1"), m.group("k1"))
        hi = _to_number(m.group("amt2"), m.group("k2") or None)
        if m.group("k2") and not m.group("k1") and lo < 1000:
            lo *= 1000  # "$120-150K"
        if not (0 < lo < hi) or hi > 20 * lo:
            continue
        context = text[max(0, m.start() - 160) : m.end()]
        tail = m.group("tail") or ""
        if _BAD_CONTEXT_RE.search(text[max(0, m.start() - 40) : m.end() + 30]):
            continue
        if not _PAY_CUE_RE.search(context + tail):
            continue
        near = text[max(0, m.start() - 60) : m.end()] + tail
        if _HOURLY_RE.search(near) or hi < 500:
            period, factor = "hour", HOURS_PER_YEAR
        elif _MONTHLY_RE.search(near):
            period, factor = "month", 12
        else:
            period, factor = "year", 1
        if period == "year" and hi < 10_000:
            continue  # not an annual salary
        if hi * factor > _MAX_ANNUAL.get(currency, _DEFAULT_MAX_ANNUAL):
            continue  # not a salary at all
        return SalaryRange(
            minimum=lo, maximum=hi, currency=currency, period=period,
            annual_min=lo * factor, annual_max=hi * factor,
            source_text=text[m.start() : m.end() - len(tail)].strip(),
        )
    return None
