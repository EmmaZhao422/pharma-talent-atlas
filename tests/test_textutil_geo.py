from __future__ import annotations

import pytest

from talent_atlas.geo import location_from_parts, parse_location, parse_locations
from talent_atlas.textutil import (
    clean_description,
    html_to_text,
    normalize_title,
    paragraphs,
    scrub_pii,
    stable_json,
)


def test_html_to_text_keeps_paragraphs_and_lists():
    html = "<p>About the role</p><ul><li>Run assays</li><li><p>Analyse data</p></li></ul><script>x()</script>"
    text = html_to_text(html)
    assert paragraphs(text)[0] == "About the role"
    assert "- Run assays" in text and "- Analyse data" in text
    assert "x()" not in text


def test_html_to_text_unescapes_double_escaped_greenhouse_content():
    assert html_to_text("&lt;p&gt;Kyowa &amp;amp; Kirin&lt;/p&gt;") == "Kyowa & Kirin"


def test_scrub_pii_removes_contacts_but_not_salaries_or_req_ids():
    text = (
        "Questions? Please contact Jane Doe at jane.doe@example.com or +1 (617) 555-1234.\n"
        "Recruiter: Hans Müller\n"
        "Your HR Recruiting Manager for this position is John Smith.\n"
        "Salary $120,000 - $150,000; requisition 2026-10-1234."
    )
    out = scrub_pii(text)
    for secret in ("Jane Doe", "jane.doe@example.com", "555-1234", "Hans Müller", "John Smith"):
        assert secret not in out
    assert "$120,000 - $150,000" in out and "2026-10-1234" in out


def test_clean_description_is_deterministic():
    html = "<div><p>Hello&nbsp;world</p></div>"
    assert clean_description(html) == clean_description(html) == "Hello world"


def test_normalize_title_drops_req_numbers_and_punctuation():
    assert normalize_title("Sr. Scientist, CAR-T (R-123456)") == normalize_title("Sr Scientist CAR T")


def test_stable_json_is_order_independent():
    assert stable_json({"b": 1, "a": [1, 2]}) == stable_json({"a": [1, 2], "b": 1})


@pytest.mark.parametrize(
    ("raw", "city", "region", "country"),
    [
        ("Cambridge, MA", "Cambridge", "MA", "US"),
        ("United States - Massachusetts - Cambridge", "Cambridge", "MA", "US"),
        ("US-MA-Cambridge", "Cambridge", "MA", "US"),
        ("Basel, Basel-City, Switzerland", "Basel", "Basel-City", "CH"),
        ("Tokyo, Japan", "Tokyo", None, "JP"),
        ("Toronto, ON", "Toronto", "ON", "CA"),
        ("Indianapolis, Indiana, United States", "Indianapolis", "IN", "US"),
        ("India - Hyderabad", "Hyderabad", None, "IN"),
        ("Germany", None, None, "DE"),
        ("Remote - United States", None, None, "US"),
        ("Bagsværd, Capital Region of Denmark, DK", "Bagsværd", "Capital Region of Denmark", "DK"),
    ],
)
def test_parse_location(raw, city, region, country):
    loc = parse_location(raw)
    assert loc is not None
    assert (loc.city, loc.region, loc.country) == (city, region, country)
    assert loc.raw == raw


def test_parse_location_placeholders_and_dedup():
    assert parse_location("2 Locations") is None
    assert parse_location("  ") is None
    assert [loc.raw for loc in parse_locations(["Boston, MA", None, "Boston, MA"])] == ["Boston, MA"]


def test_location_from_parts_normalises_country_and_state():
    loc = location_from_parts("North Chicago", "Illinois", "us", raw="North Chicago, IL, United States")
    assert loc is not None and (loc.city, loc.region, loc.country) == ("North Chicago", "IL", "US")


def test_english_heuristic():
    from talent_atlas.textutil import english_share, is_english

    en = "You will design and run experiments for the oncology team and report results to the project lead."
    de = "Wir suchen eine engagierte Person für unser Team in der Qualitätskontrolle mit Erfahrung im Labor."
    da = "Vi søger en engageret kollega til vores afdeling, og du bliver en del af et stærkt team med gode muligheder."
    assert is_english(en) and not is_english(de) and not is_english(da)
    assert english_share("") == 0.0
    assert parse_location("Shanghai, China's Mainland").country == "CN"
