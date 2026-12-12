"""Heuristic location parsing.

ATS location strings come in many dialects::

    "Cambridge, MA"                         (Greenhouse / Lever free text)
    "United States - Massachusetts - Cambridge"   (Workday hierarchical)
    "US-MA-Cambridge" / "USA - MA - Cambridge"
    "Basel, Basel-City, Switzerland"
    "Remote - United States"

The parser is deliberately conservative: when a token cannot be recognised it is left in
``raw`` only. No geocoding service is called (no network, reproducible).
"""

from __future__ import annotations

import re

from talent_atlas.models import Location

US_STATES: dict[str, str] = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "PR": "Puerto Rico", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin",
    "WY": "Wyoming",
}
_US_STATE_BY_NAME = {v.lower(): k for k, v in US_STATES.items()}

CA_PROVINCES: dict[str, str] = {
    "ON": "Ontario", "QC": "Quebec", "BC": "British Columbia", "AB": "Alberta",
    "MB": "Manitoba", "SK": "Saskatchewan", "NS": "Nova Scotia", "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador", "PE": "Prince Edward Island",
}
_CA_PROV_BY_NAME = {v.lower(): k for k, v in CA_PROVINCES.items()} | {"québec": "QC"}

# ISO alpha-2 → canonical name, plus aliases (alpha-3 and common variants).
COUNTRIES: dict[str, tuple[str, ...]] = {
    "US": ("united states", "united states of america", "usa", "u.s.", "u.s.a.", "us"),
    "CA": ("canada", "can"),
    "GB": ("united kingdom", "uk", "u.k.", "great britain", "gbr", "england", "scotland", "wales"),
    "IE": ("ireland", "irl"),
    "DE": ("germany", "deutschland", "deu"),
    "FR": ("france", "fra"),
    "CH": ("switzerland", "schweiz", "suisse", "che"),
    "IT": ("italy", "italia", "ita"),
    "ES": ("spain", "españa", "esp"),
    "PT": ("portugal", "prt"),
    "NL": ("netherlands", "the netherlands", "nld"),
    "BE": ("belgium", "bel"),
    "LU": ("luxembourg",),
    "DK": ("denmark", "dnk"),
    "SE": ("sweden", "swe"),
    "NO": ("norway", "nor"),
    "FI": ("finland", "fin"),
    "AT": ("austria", "aut"),
    "PL": ("poland", "pol"),
    "CZ": ("czech republic", "czechia", "cze"),
    "HU": ("hungary", "hun"),
    "RO": ("romania", "rou"),
    "BG": ("bulgaria",),
    "GR": ("greece", "grc"),
    "SI": ("slovenia", "svn"),
    "SK": ("slovakia", "svk"),
    "HR": ("croatia",),
    "RS": ("serbia",),
    "UA": ("ukraine",),
    "TR": ("turkey", "türkiye", "turkiye", "tur"),
    "IL": ("israel", "isr"),
    "AE": ("united arab emirates", "uae"),
    "SA": ("saudi arabia",),
    "EG": ("egypt",),
    "ZA": ("south africa", "zaf"),
    "IN": ("india", "ind"),
    "CN": ("china", "chn", "people's republic of china", "china's mainland", "mainland china",
           "china mainland", "prc"),
    "HK": ("hong kong", "hkg"),
    "TW": ("taiwan", "twn"),
    "JP": ("japan", "jpn"),
    "KR": ("south korea", "korea", "republic of korea", "korea, republic of", "kor"),
    "SG": ("singapore", "sgp"),
    "MY": ("malaysia", "mys"),
    "TH": ("thailand", "tha"),
    "VN": ("vietnam", "viet nam"),
    "PH": ("philippines", "phl"),
    "ID": ("indonesia", "idn"),
    "AU": ("australia", "aus"),
    "NZ": ("new zealand", "nzl"),
    "BR": ("brazil", "brasil", "bra"),
    "MX": ("mexico", "méxico", "mex"),
    "AR": ("argentina", "arg"),
    "CL": ("chile", "chl"),
    "CO": ("colombia", "col"),
    "PE": ("peru", "per"),
    "CR": ("costa rica",),
    "PA": ("panama",),
    "PR": ("puerto rico", "pri"),
    "RU": ("russia", "russian federation", "rus"),
    "KZ": ("kazakhstan",),
    "AZ": ("azerbaijan",),
    "UZ": ("uzbekistan",),
    "BY": ("belarus",),
    "GE": ("georgia (country)",),
    "LT": ("lithuania",),
    "LV": ("latvia",),
    "EE": ("estonia",),
    "BA": ("bosnia and herzegovina",),
    "ME": ("montenegro",),
    "MK": ("north macedonia",),
    "PK": ("pakistan",),
    "BD": ("bangladesh",),
    "NG": ("nigeria",),
    "KE": ("kenya",),
    "MA": ("morocco",),
    "DZ": ("algeria",),
    "TN": ("tunisia",),
    "QA": ("qatar",),
    "KW": ("kuwait",),
    "JO": ("jordan",),
    "LB": ("lebanon",),
    "EC": ("ecuador",),
    "UY": ("uruguay",),
    "DO": ("dominican republic",),
    "GT": ("guatemala",),
}
_COUNTRY_BY_ALIAS: dict[str, str] = {}
for _code, _aliases in COUNTRIES.items():
    for _a in _aliases:
        _COUNTRY_BY_ALIAS[_a] = _code
# Two-letter codes are ambiguous with US states (CA, IN, DE, ...), so they are only
# honoured in positions where a country is expected (see ``_as_country``).
_ISO2 = set(COUNTRIES)

_REMOTE_RE = re.compile(r"\b(remote|home[- ]based|field[- ]based|work from home|virtual)\b", re.I)
_MULTI_RE = re.compile(r"^\s*(\d+)\s+locations?\s*$", re.I)
_PAREN_RE = re.compile(r"\s*\([^)]*\)")


def _as_country(token: str, *, allow_iso2: bool) -> str | None:
    t = token.strip().lower()
    if t in _COUNTRY_BY_ALIAS and (len(t) > 2 or allow_iso2):
        return _COUNTRY_BY_ALIAS[t]
    if allow_iso2 and token.strip().upper() in _ISO2 and len(token.strip()) == 2:
        return token.strip().upper()
    return None


def _as_us_state(token: str) -> str | None:
    t = token.strip()
    if t.upper() in US_STATES and len(t) == 2 and t.isupper():
        return t.upper()
    return _US_STATE_BY_NAME.get(t.lower())


def _as_ca_province(token: str) -> str | None:
    t = token.strip()
    if t.upper() in CA_PROVINCES and len(t) == 2 and t.isupper():
        return t.upper()
    return _CA_PROV_BY_NAME.get(t.lower())


def is_remote_text(text: str | None) -> bool:
    return bool(text and _REMOTE_RE.search(text))


def parse_location(raw: str | None) -> Location | None:
    """Parse one free-text location string. Returns ``None`` for empty / placeholder strings."""
    if raw is None:
        return None
    raw = re.sub(r"\s+", " ", raw).strip()
    if not raw or _MULTI_RE.match(raw):
        return None
    work = _REMOTE_RE.sub("", raw)
    work = _PAREN_RE.sub("", work).strip(" -,/|:")
    if not work:
        return Location(raw=raw)

    if "," in work:
        tokens = [t.strip() for t in work.split(",") if t.strip()]
        hierarchical = False
    else:
        # hierarchical dialect: "United States - Massachusetts - Cambridge", "US-MA-Cambridge"
        tokens = [t.strip() for t in re.split(r"\s+[-–—]\s+", work) if t.strip()]
        if len(tokens) == 1 and re.match(r"^[A-Z]{2,3}-[A-Z]{2,3}-", work):
            tokens = [t.strip() for t in work.split("-", 2)]
        hierarchical = len(tokens) > 1
    if hierarchical and _as_country(tokens[0], allow_iso2=True):
        tokens = tokens[::-1]  # now city-first, country-last like the comma dialect

    city: str | None = None
    region: str | None = None
    country: str | None = None

    if len(tokens) == 1:
        tok = tokens[0]
        country = _as_country(tok, allow_iso2=False)
        if not country:
            state = _US_STATE_BY_NAME.get(tok.lower())
            if state:
                region, country = state, "US"
            else:
                city = tok
        return Location(raw=raw, city=city, region=region, country=country)

    last = tokens[-1]
    country = _as_country(last, allow_iso2=len(tokens) >= 3 or hierarchical)
    rest = tokens[:-1] if country else tokens
    if not country:
        state = _as_us_state(last)
        prov = None if state else _as_ca_province(last)
        if state:
            country, region, rest = "US", state, tokens[:-1]
        elif prov:
            country, region, rest = "CA", prov, tokens[:-1]
        else:
            # a 2-letter trailing token that is a country code but not a US state
            c2 = _as_country(last, allow_iso2=True)
            if c2:
                country, rest = c2, tokens[:-1]
    if rest and region is None and len(rest) >= 2:
        cand = rest[-1]
        if country == "US":
            region = _as_us_state(cand) or region
        elif country == "CA":
            region = _as_ca_province(cand) or region
        if region is None:
            region = cand
        rest = rest[:-1]
    elif rest and region is None and country == "US" and _as_us_state(rest[-1]) and len(rest) == 1:
        # "Massachusetts, United States" → region only
        region, rest = _as_us_state(rest[-1]), []
    if rest:
        city = rest[-1]
    return Location(raw=raw, city=city, region=region, country=country)


def parse_locations(raws: list[str | None]) -> list[Location]:
    """Parse and de-duplicate a list of raw location strings, preserving order."""
    seen: set[str] = set()
    out: list[Location] = []
    for raw in raws:
        loc = parse_location(raw)
        if loc and loc.raw not in seen:
            seen.add(loc.raw)
            out.append(loc)
    return out


def location_from_parts(
    city: str | None, region: str | None, country: str | None, raw: str | None = None
) -> Location | None:
    """Build a Location from structured fields (JSON-LD PostalAddress, SmartRecruiters...)."""
    city = (city or "").strip() or None
    region = (region or "").strip() or None
    country_in = (country or "").strip() or None
    code = _as_country(country_in, allow_iso2=True) if country_in else None
    if region and code == "US":
        region = _as_us_state(region) or region
    elif region and code == "CA":
        region = _as_ca_province(region) or region
    if not (city or region or country_in or raw):
        return None
    label = raw or ", ".join(p for p in (city, region, country_in) if p)
    return Location(raw=label, city=city, region=region, country=code or country_in)


def normalize_country(value: str | None) -> str | None:
    """Map a stored country value (ISO code or name) to an ISO alpha-2 code when possible.

    Snapshots keep whatever the parser produced on the crawl day; applying this at read
    time lets later improvements of the country table reach old rows too.
    """
    if not value:
        return None
    return _as_country(value, allow_iso2=True) or value
