from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from talent_atlas.adapters import ADAPTERS
from talent_atlas.registry import CRAWLABLE, Company, Registry, Route, RouteStatus, load_registry
from talent_atlas.site.minimd import render

REPO = Path(__file__).resolve().parents[1]


def test_registry_loads_and_every_crawlable_route_is_well_formed():
    reg = load_registry(REPO / "registry/companies.yaml")
    assert len(reg.companies) == 50 and len(set(reg.slugs())) == 50
    assert sorted(c.rank for c in reg.companies) == list(range(1, 51))
    for company in reg.companies:
        for route in company.routes:
            assert route.ats in ADAPTERS, f"{company.slug}: unknown adapter {route.ats}"
            if route.status in CRAWLABLE:
                missing = [k for k in ADAPTERS[route.ats].required_config if not route.config.get(k)]
                assert not missing, f"{company.slug}/{route.ats}: missing {missing}"
            assert route.evidence, f"{company.slug}/{route.ats}: every route needs evidence"


def test_registry_coverage_statement_is_consistent():
    reg = load_registry(REPO / "registry/companies.yaml")
    cov = reg.coverage_summary()
    assert sum(cov["by_coverage"].values()) == 50
    assert sum(cov["ok_by_route"].values()) == cov["by_coverage"]["ok"]
    for c in reg.companies:
        route = c.crawl_route()
        assert (route is None) == (c.coverage == "no_permitted_route")
        if route is not None:
            assert route.status in CRAWLABLE  # gated / disallowed routes are never selected


def test_gated_routes_are_skipped_unless_rechecking():
    company = Company(slug="x", name="X", routes=[
        Route(ats="workday", config={"host": "h", "tenant": "t", "site": "s"}, status=RouteStatus.GATED),
        Route(ats="jsonld", config={"sitemaps": ["https://x/sitemap.xml"]}, status=RouteStatus.UNTESTED),
    ])
    assert company.crawl_route().ats == "jsonld" and company.coverage == "untested"
    only_gated = Company(slug="y", name="Y", routes=[company.routes[0]])
    assert only_gated.crawl_route() is None and only_gated.coverage == "no_permitted_route"
    assert only_gated.crawl_route(include_gated=True).ats == "workday"
    disallowed = Company(slug="z", name="Z", routes=[Route(ats="smartrecruiters", status=RouteStatus.DISALLOWED)])
    assert disallowed.crawl_route(include_gated=True) is None  # robots.txt is never overridden


def test_registry_rejects_bad_slugs_and_duplicates(tmp_path):
    with pytest.raises(ValueError):
        Company(slug="Bad Slug", name="x")
    path = tmp_path / "r.yaml"
    path.write_text(yaml.safe_dump({"companies": [{"slug": "a", "name": "A"}, {"slug": "a", "name": "A2"}]}))
    with pytest.raises(ValueError, match="duplicate"):
        load_registry(path)
    assert Registry(companies=[]).coverage_summary()["companies"] == 0


def test_minimd_renders_the_subset_we_use_and_escapes_html():
    html = render(
        "# Title\n\nSome *emphasis*, **bold**, `code` and a [link](https://example.org).\n\n"
        "- item one\n- item two\n  continued\n\n1. first\n2. second\n\n"
        "```\nS(t) = prod (1 - d/n) <tag>\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n<script>alert(1)</script>\n"
    )
    assert '<h1 id="title">Title</h1>' in html
    assert "<em>emphasis</em>" in html and "<strong>bold</strong>" in html and "<code>code</code>" in html
    assert '<a href="https://example.org">link</a>' in html
    assert "<li>item two continued</li>" in html and "<ol><li>first</li>" in html
    assert "S(t) = prod (1 - d/n) &lt;tag&gt;" in html
    assert "<th>a</th>" in html and "<td>2</td>" in html
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_docs_methodology_renders():
    html = render((REPO / "docs/methodology.md").read_text(encoding="utf-8"))
    assert "Kaplan" in html and "<h2" in html and len(html) > 5000


def test_site_json_is_strict_json_even_with_missing_values(tmp_path):
    import json

    import numpy as np
    import pandas as pd

    from talent_atlas.site.build import _write_json

    obj = {"a": float("nan"), "b": [np.float64("nan"), np.int64(3), pd.NaT], "c": {"d": float("inf")},
           "e": pd.Timestamp("2026-12-12"), "f": None, "g": "text"}
    _write_json(tmp_path / "x.json", obj)
    text = (tmp_path / "x.json").read_text()
    assert "NaN" not in text and "Infinity" not in text
    assert json.loads(text) == {"a": None, "b": [None, 3, None], "c": {"d": None},
                                "e": "2026-12-12", "f": None, "g": "text"}
