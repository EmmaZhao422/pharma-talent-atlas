"""Extract schema.org ``JobPosting`` data from HTML: JSON-LD first, microdata second.

This is the vendor-neutral fallback route: most career sites (Phenom, SuccessFactors RMK,
iCIMS, TalentBrew, Paradox, custom builds) expose JobPosting structured data for Google
for Jobs, so a sitemap + this parser yields a usable feed without vendor-specific code.
"""

from __future__ import annotations

import datetime as dt
import html as html_lib
import json
import re
from typing import Any

from bs4 import BeautifulSoup, Tag

from talent_atlas.adapters.base import normalize_employment_type
from talent_atlas.geo import location_from_parts, parse_location
from talent_atlas.models import Location

_JSONLD_RE = re.compile(
    r"<script[^>]+type=[\"']application/ld(?:\+|&#x2B;|&#43;|&plus;)json[\"'][^>]*>(.*?)</script>",
    re.I | re.S,
)
_DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_TEXT_DATE_RE = re.compile(r"\b([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(?:\d{2}:\d{2}:\d{2}\s+\w+\s+)?(\d{4})")


def parse_date(value: Any) -> dt.date | None:
    """Parse ISO dates/timestamps and textual forms like ``Fri Dec 05 00:00:00 UTC 2026``."""
    if not value:
        return None
    s = str(value)
    m = _DATE_RE.search(s)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = _TEXT_DATE_RE.search(s)
    if m and m.group(1).lower() in _MONTHS:
        try:
            return dt.date(int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2)))
        except ValueError:
            return None
    return None


def _loads_lenient(blob: str) -> Any | None:
    blob = blob.strip()
    if blob.startswith("<!--"):
        blob = blob[4:]
    if blob.endswith("-->"):
        blob = blob[:-3]
    try:
        return json.loads(blob, strict=False)
    except ValueError:
        try:  # literal newlines / tabs inside strings are a common authoring error
            return json.loads(re.sub(r"[\r\n\t]+", " ", blob), strict=False)
        except ValueError:
            return None


def _iter_nodes(obj: Any) -> Any:
    if isinstance(obj, list):
        for item in obj:
            yield from _iter_nodes(item)
    elif isinstance(obj, dict):
        yield obj
        if "@graph" in obj:
            yield from _iter_nodes(obj["@graph"])


def _is_job_posting(node: dict[str, Any]) -> bool:
    t = node.get("@type")
    types = t if isinstance(t, list) else [t]
    return any(isinstance(x, str) and x.lower() == "jobposting" for x in types)


def find_jobposting_jsonld(html: str) -> dict[str, Any] | None:
    """Return the first schema.org JobPosting JSON-LD object embedded in ``html``."""
    for match in _JSONLD_RE.finditer(html):
        data = _loads_lenient(match.group(1))
        if data is None:
            continue
        for node in _iter_nodes(data):
            if _is_job_posting(node):
                return node
    return None


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _text(value: Any) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("name") or value.get("value") or value.get("@value")
    if value is None:
        return None
    s = html_lib.unescape(str(value)).strip()
    if s.upper() in {"UNAVAILABLE", "N/A", "NA", "NONE", "NOT APPLICABLE"}:
        return None
    return s or None


def _jsonld_locations(node: dict[str, Any]) -> list[Location]:
    out: list[Location] = []
    seen: set[str] = set()
    for place in _as_list(node.get("jobLocation")):
        loc: Location | None = None
        if isinstance(place, str):
            loc = parse_location(place)
        elif isinstance(place, dict):
            addr = place.get("address")
            if isinstance(addr, str):
                loc = parse_location(addr)
            elif isinstance(addr, dict):
                locality = _text(addr.get("addressLocality"))
                region = _text(addr.get("addressRegion"))
                country = _text(addr.get("addressCountry"))
                if locality and "," in locality and not region and not country:
                    loc = parse_location(locality)  # e.g. "North Chicago, IL" in one field
                else:
                    loc = location_from_parts(locality, region, country)
            if loc is None and place.get("name"):
                loc = parse_location(str(place["name"]))
        if loc and loc.raw not in seen:
            seen.add(loc.raw)
            out.append(loc)
    return out


def _identifier(node: dict[str, Any]) -> str | None:
    ident = node.get("identifier")
    if isinstance(ident, dict):
        return _text(ident.get("value"))
    return _text(ident)


def jsonld_to_fields(node: dict[str, Any]) -> dict[str, Any]:
    """Map a JobPosting JSON-LD node onto canonical Posting field values."""
    remote = None
    if "telecommute" in str(node.get("jobLocationType") or "").lower():
        remote = "remote"
    emp = node.get("employmentType")
    emp_s = emp[0] if isinstance(emp, list) and emp else emp
    fields: dict[str, Any] = {
        "title": _text(node.get("title")) or _text(node.get("name")),
        "description_html": node.get("description") if isinstance(node.get("description"), str) else None,
        "locations": _jsonld_locations(node),
        "posted_date": parse_date(node.get("datePosted")),
        "employment_type": normalize_employment_type(str(emp_s)) if emp_s else None,
        "remote": remote,
        "req_id": _identifier(node),
        "department": _text(node.get("occupationalCategory")) or _text(node.get("industry")),
        "valid_through": parse_date(node.get("validThrough")),
    }
    salary = _salary_sentence(node.get("baseSalary"))
    benefits = node.get("jobBenefits")
    if not salary and isinstance(benefits, str) and re.search(r"[$€£]\s?\d", benefits):
        salary = f"Structured pay range: {benefits.strip()}."  # some sites put pay here
    if salary and fields["description_html"]:
        fields["description_html"] += f"<p>{salary}</p>"
    return fields


def _salary_sentence(base: Any) -> str | None:
    """Render structured ``baseSalary`` as a sentence so the salary parser can see it."""
    if not isinstance(base, dict):
        return None
    value = base.get("value")
    currency = base.get("currency") or ""
    if isinstance(value, dict) and value.get("minValue") and value.get("maxValue"):
        unit = str(value.get("unitText") or "YEAR").lower()
        return (
            f"Structured pay range: {currency} {value['minValue']} - {value['maxValue']} per {unit}."
        )
    return None


def microdata_to_fields(html: str) -> dict[str, Any] | None:
    """Fallback: schema.org microdata (``itemprop=...``) as used by SuccessFactors RMK sites."""
    soup = BeautifulSoup(html, "lxml")
    scope: Tag | None = soup.find(attrs={"itemtype": re.compile("JobPosting", re.I)})  # type: ignore[assignment]
    root: Tag = scope or soup

    def props(name: str) -> list[Tag]:
        # Prefer the JobPosting scope, but fall back to the whole page: some RMK themes
        # (e.g. STADA's) put the itemprop elements outside the itemscope element.
        for container in (root, soup):
            found = [el for el in container.find_all(attrs={"itemprop": name}) if isinstance(el, Tag)]
            if found:
                return found
        return []

    def prop_text(name: str) -> str | None:
        els = props(name)
        if not els:
            return None
        el = els[0]
        return (str(el.get("content") or "") or el.get_text(" ", strip=True)).strip() or None

    title = prop_text("title")
    desc_els = props("description")
    if not title or not desc_els:
        return None
    # a description split over several elements (intro / tasks / offer) is concatenated
    description_html = "\n".join(
        str(el.get("content")) if el.get("content") else el.decode_contents() for el in desc_els
    )
    raw_locs: list[str] = []
    for el in props("jobLocation"):
        txt = (str(el.get("content") or "") or el.get_text(" ", strip=True)).strip()
        if txt:
            raw_locs.append(re.sub(r"\s+", " ", txt))
    if not raw_locs:
        for el in soup.select(".jobGeoLocation"):
            raw_locs.append(el.get_text(" ", strip=True))
    locations: list[Location] = []
    for raw in raw_locs:
        loc = parse_location(raw)
        if loc and loc.raw not in {x.raw for x in locations}:
            locations.append(loc)
    return {
        "title": title,
        "description_html": description_html,
        "locations": locations,
        "posted_date": parse_date(prop_text("datePosted")),
        "employment_type": normalize_employment_type(prop_text("employmentType")),
        "remote": None,
        "req_id": prop_text("identifier"),
        "department": prop_text("occupationalCategory") or prop_text("industry"),
        "valid_through": parse_date(prop_text("validThrough")),
    }


def extract_job_fields(html: str) -> dict[str, Any] | None:
    """JSON-LD if present (and it has a title), else microdata, else ``None``."""
    node = find_jobposting_jsonld(html)
    if node:
        fields = jsonld_to_fields(node)
        if fields.get("title"):
            if not fields.get("description_html"):
                micro = microdata_to_fields(html)
                if micro:
                    fields["description_html"] = micro["description_html"]
            return fields
    return microdata_to_fields(html)
