"""Company registry: which company can be crawled through which route.

A *route* is one way of reading a company's public postings (an ATS API, or a sitemap +
schema.org JobPosting pages). Every route carries an honest status:

``ok``                  answered normally when last checked (``checked_on``)
``untested``            written from documentation / inference, never run live
``gated``               the host answers with a bot challenge / 429 / 403. We back off and do
                        **not** work around it; the route is skipped by ``atlas crawl``.
``disallowed``          robots.txt forbids it
``broken``              endpoint wrong or gone (404, unexpected payload)

A company with no ``ok``/``untested`` route is reported as ``no_permitted_route``: coverage
honesty ("N of 50 covered, by route") is part of the deliverable.
"""

from __future__ import annotations

import re
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator

DEFAULT_REGISTRY_PATH = Path("registry/companies.yaml")


class RouteStatus(StrEnum):
    OK = "ok"
    UNTESTED = "untested"
    GATED = "gated"
    DISALLOWED = "disallowed"
    BROKEN = "broken"


CRAWLABLE = frozenset({RouteStatus.OK, RouteStatus.UNTESTED})


class Route(BaseModel):
    ats: str  # adapter name (see talent_atlas.adapters.ADAPTERS)
    config: dict[str, Any] = Field(default_factory=dict)  # adapter-specific endpoint params
    status: RouteStatus = RouteStatus.UNTESTED
    checked_on: str | None = None  # ISO date of the last live check
    evidence: str | None = None  # what was observed (status code, totals, robots rule...)
    request_budget: int | None = None  # per-run override
    min_interval_s: float | None = None  # per-host override (seconds between requests)


class Company(BaseModel):
    slug: str  # stable identifier used in file names and posting keys
    name: str
    routes: list[Route] = Field(default_factory=list)
    enabled: bool = True
    rank: int | None = None  # position in the top-50 list, if known
    hq_country: str | None = None
    ticker: str | None = None
    notes: str | None = None

    @field_validator("slug")
    @classmethod
    def _slug_ok(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", v):
            raise ValueError(f"invalid slug {v!r}: use lowercase letters, digits, '-' or '_'")
        return v

    def crawl_route(self, *, include_gated: bool = False) -> Route | None:
        """First crawlable route in registry order (``ok`` before ``untested``)."""
        allowed = set(CRAWLABLE) | ({RouteStatus.GATED} if include_gated else set())
        for wanted in (RouteStatus.OK, RouteStatus.UNTESTED, RouteStatus.GATED):
            for route in self.routes:
                if route.status == wanted and wanted in allowed:
                    return route
        return None

    @property
    def coverage(self) -> str:
        """``ok`` / ``untested`` / ``no_permitted_route`` summary for coverage reports."""
        statuses = {r.status for r in self.routes}
        if RouteStatus.OK in statuses:
            return "ok"
        if RouteStatus.UNTESTED in statuses:
            return "untested"
        return "no_permitted_route"


class Registry(BaseModel):
    companies: list[Company]

    def get(self, slug: str) -> Company:
        for c in self.companies:
            if c.slug == slug:
                return c
        raise KeyError(f"unknown company slug: {slug}")

    def enabled(self) -> list[Company]:
        return [c for c in self.companies if c.enabled]

    def slugs(self) -> list[str]:
        return [c.slug for c in self.companies]

    def coverage_summary(self) -> dict[str, Any]:
        """Counts for the "N of 50 covered, by route" statement."""
        by_cov: dict[str, int] = {}
        by_route: dict[str, int] = {}
        for c in self.companies:
            by_cov[c.coverage] = by_cov.get(c.coverage, 0) + 1
            route = c.crawl_route()
            if route is not None and c.coverage == "ok":
                by_route[route.ats] = by_route.get(route.ats, 0) + 1
        return {"companies": len(self.companies), "by_coverage": by_cov, "ok_by_route": by_route}


def load_registry(path: Path | str = DEFAULT_REGISTRY_PATH) -> Registry:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    reg = Registry.model_validate(data)
    slugs = reg.slugs()
    dupes = {s for s in slugs if slugs.count(s) > 1}
    if dupes:
        raise ValueError(f"duplicate company slugs in registry: {sorted(dupes)}")
    return reg
