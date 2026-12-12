"""SAP SuccessFactors Recruiting Marketing (RMK) career-site adapter.

RMK sites publish ``/sitemap.xml`` with one ``/job/{slug}/{id}/`` URL per posting. Job pages
carry schema.org *microdata* (``itemprop="title"`` / ``"description"``) plus
``data-careersite-propertyid`` tokens (location, date, facility, ...), not JSON-LD.

The RSS feed (``/services/rss/job/``) is deliberately **not** used: RMK robots.txt files
disallow ``/services/``.
"""

from __future__ import annotations

import re
from typing import Any, ClassVar

from bs4 import BeautifulSoup

from talent_atlas.adapters.jsonld import JsonLdAdapter
from talent_atlas.adapters.structured import extract_job_fields, parse_date
from talent_atlas.geo import parse_location
from talent_atlas.models import Location


class SuccessFactorsAdapter(JsonLdAdapter):
    name: ClassVar[str] = "successfactors"
    default_url_pattern: ClassVar[str] = r"/job/[^/]+/\d+/?$"
    default_id_pattern: ClassVar[str | None] = r"/job/[^/]+/(\d+)/?$"
    lastmod_is_meaningful: ClassVar[bool] = False  # RMK stamps every URL with one build date

    def extract_fields(self, html: str) -> dict[str, Any] | None:
        fields = extract_job_fields(html)
        if not fields:
            return None
        soup = BeautifulSoup(html, "lxml")
        tokens = _layout_tokens(soup)
        if not fields.get("locations"):
            loc = _location_from_tokens(tokens, soup)
            fields["locations"] = [loc] if loc else []
        if not fields.get("posted_date"):
            fields["posted_date"] = parse_date(_first(tokens, "date", "posted date", "date posted"))
        if not fields.get("department"):
            fields["department"] = _first(
                tokens, "department", "category", "function", "job family", "facility", "functional area"
            )
        if not fields.get("req_id"):
            req = _first(tokens, "req id", "requisition id", "job id", "requisition number") or ""
            fields["req_id"] = req if re.fullmatch(r"[A-Za-z]{0,4}-?\d{3,}", req) else None
        return fields


def _layout_tokens(soup: BeautifulSoup) -> dict[str, str]:
    """Key/value pairs of an RMK job page, keyed by lower-cased label or property id.

    Tenants configure these freely ("Location:", "Job Location (Long):", ``customfield2``),
    so both the visible label and the ``data-careersite-propertyid`` are collected.
    """
    tokens: dict[str, str] = {}
    for label in soup.select(".joblayouttoken-label"):
        key = label.get_text(" ", strip=True).rstrip(":").strip().lower()
        sibling = label.find_next_sibling()
        value = re.sub(r"\s+", " ", sibling.get_text(" ", strip=True)) if sibling else ""
        if key and value:
            tokens.setdefault(key, value)
    for el in soup.find_all(attrs={"data-careersite-propertyid": True}):
        key = str(el["data-careersite-propertyid"]).lower()
        if key != "description":
            value = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
            if value:
                tokens.setdefault(key, value)
    return tokens


def _first(tokens: dict[str, str], *keys: str) -> str | None:
    for key in keys:
        if tokens.get(key):
            return tokens[key]
    return None


def _location_from_tokens(tokens: dict[str, str], soup: BeautifulSoup) -> Location | None:
    place = _first(tokens, "location", "job location (long)", "job location", "city", "work location")
    country = _first(tokens, "country/region", "country")
    if not country:
        for name in ("addressCountry", "streetAddress"):  # some themes put the ISO code here
            meta = soup.find("meta", attrs={"itemprop": name})
            code = str(meta.get("content") or "").strip() if meta else ""
            if re.fullmatch(r"[A-Z]{2}", code):
                country = code
                break
    if not place and not country:
        return None
    if place and country and country.lower() not in place.lower():
        loc = parse_location(place)
        parsed_country = parse_location(country)
        iso = (
            parsed_country.country
            if parsed_country and parsed_country.country
            else country if len(country) == 2 else None
        )
        if loc is not None and loc.country is None and iso:
            return Location(raw=f"{place}, {country}", city=loc.city, region=loc.region, country=iso)
        return loc
    return parse_location(place or country)
