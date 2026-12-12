"""Canonical data models shared by every stage of the pipeline.

The models here are the *contract* between adapters (which speak each ATS's dialect)
and everything downstream (storage, lifecycle, extraction, analytics).
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from talent_atlas.textutil import sha256_hex, stable_json


class DatePrecision(StrEnum):
    """How much we trust an ATS-reported posting date."""

    EXACT = "exact"  # an ISO date/timestamp reported by the ATS
    RELATIVE = "relative"  # derived from "Posted 3 Days Ago" (+/- 1 day)
    AT_OR_BEFORE = "at_or_before"  # "Posted 30+ Days Ago", sitemap lastmod: true date <= this
    UNKNOWN = "unknown"


class CrawlStatus(StrEnum):
    """Outcome of one company crawl on one day."""

    COMPLETE = "complete"  # list enumeration verified against the ATS-reported total
    PARTIAL = "partial"  # some postings fetched, but enumeration is known to be incomplete
    FAILED = "failed"  # nothing usable
    GATED = "gated"  # host refused us (403 / 429 / challenge page): NOT "zero postings"
    SKIPPED = "skipped"  # robots.txt disallow, disabled in registry, or circuit open


class Location(BaseModel):
    """A parsed posting location. ``raw`` is always preserved."""

    model_config = ConfigDict(frozen=True)

    raw: str
    city: str | None = None
    region: str | None = None  # state / province / canton
    country: str | None = None  # ISO 3166-1 alpha-2 when recognised

    @property
    def site_label(self) -> str:
        """Human label used for hub analysis: ``City, Region, CC`` with missing parts dropped."""
        parts = [p for p in (self.city, self.region, self.country) if p]
        return ", ".join(parts) if parts else self.raw


class Posting(BaseModel):
    """One job posting as observed on one crawl, normalised across ATS vendors.

    Privacy: adapters must never populate recruiter / hiring-manager names or e-mail
    addresses; description text is passed through :func:`talent_atlas.textutil.scrub_pii`.
    """

    company: str  # registry slug, e.g. "pfizer"
    ats: str  # adapter name, e.g. "workday"
    source_id: str  # ATS-native unique posting id (stable across crawls)
    req_id: str | None = None  # human-facing requisition number, may be shared by postings
    title: str
    locations: list[Location] = Field(default_factory=list)
    posted_date: dt.date | None = None
    posted_date_precision: DatePrecision = DatePrecision.UNKNOWN
    employment_type: str | None = None  # full_time / part_time / contract / intern / temporary
    remote: str | None = None  # remote / hybrid / onsite
    department: str | None = None  # ATS-reported category / job family, verbatim
    apply_url: str
    description: str | None = None  # clean text; None until the detail page was fetched
    description_hash: str | None = None
    detail_date: dt.date | None = None  # crawl date on which the description was last fetched
    raw_hash: str | None = None  # sha256 of the raw ATS payload(s) this record was built from
    list_token: str | None = None  # opaque change token from the list endpoint (lastmod, t_update)
    list_hash: str | None = None  # hash of list-level fields; a change triggers a detail refetch

    @property
    def posting_key(self) -> str:
        """Stable identity of a posting across crawls: ``company:ats:source_id``."""
        return f"{self.company}:{self.ats}:{self.source_id}"

    @property
    def content_hash(self) -> str:
        """Hash of the semantically meaningful content, used for edit detection.

        Deliberately excludes ``posted_date`` (relative dates drift daily on Workday),
        ``detail_date`` and ``raw_hash`` (payloads contain volatile tokens).
        """
        payload = {
            "title": self.title.strip(),
            "locations": sorted(loc.raw for loc in self.locations),
            "employment_type": self.employment_type,
            "remote": self.remote,
            "department": self.department,
            "description_hash": self.description_hash,
        }
        return sha256_hex(stable_json(payload))[:32]

    def compute_list_hash(self) -> str:
        """Hash of what the *list* endpoint shows (set on stubs before detail enrichment)."""
        payload = {
            "title": self.title.strip(),
            "locations": sorted(loc.raw for loc in self.locations),
            "req_id": self.req_id,
            "token": self.list_token,
        }
        return sha256_hex(stable_json(payload))[:16]

    def to_snapshot_row(self) -> dict[str, Any]:
        """Light row stored in ``data/snapshots``; the description text is stored elsewhere."""
        row = self.model_dump(mode="json", exclude={"description"})
        row["posting_key"] = self.posting_key
        row["content_hash"] = self.content_hash
        return row

    @classmethod
    def from_snapshot_row(cls, row: dict[str, Any]) -> Posting:
        data = {k: v for k, v in row.items() if k not in {"posting_key", "content_hash"}}
        return cls.model_validate(data)


class ListResult(BaseModel):
    """Result of enumerating a company's postings."""

    postings: list[Posting]
    reported_total: int | None = None  # what the ATS says the total is, if it says
    notes: list[str] = Field(default_factory=list)


class CrawlHealth(BaseModel):
    """Per-company, per-day crawl-health record (``{company}.meta.json``)."""

    company: str
    ats: str
    crawl_date: dt.date
    status: CrawlStatus
    runner: str = "unknown"  # "github-actions" / "local" / "offline-demo"
    gated: bool = False  # the host answered with a block / challenge at some point
    reported_total: int | None = None
    fetched: int = 0
    completeness: float | None = None  # fetched / reported_total
    details_fetched: int = 0
    details_pending: int = 0  # postings still without a description
    requests: int = 0
    retries: int = 0
    http_errors: int = 0
    duration_s: float = 0.0
    notes: list[str] = Field(default_factory=list)
    simulated: bool = False  # True for the offline demo timeline; never True for live data
    started_at: dt.datetime | None = None
