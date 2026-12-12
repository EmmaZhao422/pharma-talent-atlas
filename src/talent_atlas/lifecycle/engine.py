"""Lifecycle engine: turns daily snapshots into a slowly-changing-dimension posting table.

Evidence model
--------------
Each *route stream* ``(company, ats)`` is a sequence of crawl days, each with a status:

``complete``   the enumeration was verified against the ATS total. Presence **and absence**
               are informative.
``partial``    presence is informative, absence is **not** (we may simply have missed it).
``gated`` / ``failed`` / ``skipped``   no information at all.

Rules
-----
* ``first_seen`` / ``last_seen``: first / last day the posting key was present.
* A posting is **closed** only after it was absent from ``close_after`` consecutive
  *complete* crawls of its stream (partial/failed days in between neither count nor reset).
  ``closed_at`` is the date of the first of those complete crawls, so the true closing
  time lies in the interval ``(last_seen, closed_at]`` (``close_uncertainty_days``).
* A key that re-appears after closure starts a new *spell* (re-opened posting).
* ``left_truncated``: the posting was first seen before any complete crawl of its stream
  existed as a baseline, so its true opening predates our observation window.
* Postings still open at the end of the data are **right-censored** at ``last_seen``.
  Postings of a stream that is no longer crawled (the company switched route) are censored
  with status ``censored_route_change`` instead of being closed.
* Content changes create a new *version*. The first arrival of a description is a
  ``backfill``, not an ``edit``.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from talent_atlas.geo import normalize_country
from talent_atlas.models import CrawlStatus

_INFORMATIVE = (CrawlStatus.COMPLETE, CrawlStatus.PARTIAL)
_VERSION_FIELDS = (
    "title", "locations", "employment_type", "remote", "department", "description_hash",
)


@dataclass(frozen=True)
class LifecycleConfig:
    close_after: int = 2  # consecutive complete crawls without the posting => closed
    date_bump_days: int = 7  # an exact posted_date moving forward by >= this is a "bump"


@dataclass
class CrawlDay:
    """One company-day of evidence."""

    date: dt.date
    company: str
    ats: str
    status: CrawlStatus
    rows: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Spell:
    spell_no: int
    first_seen: dt.date
    last_seen: dt.date
    closed_at: dt.date | None = None


@dataclass
class Version:
    version_no: int
    valid_from: dt.date
    content_hash: str
    change_type: str  # initial / backfill / edit
    changed_fields: list[str]
    row: dict[str, Any]
    valid_to: dt.date | None = None  # last day this version was observed


@dataclass
class PostingState:
    posting_key: str
    company: str
    ats: str
    spells: list[Spell]
    versions: list[Version]
    left_truncated: bool
    open_uncertainty_days: int  # days since the previous complete crawl when first seen
    miss_count: int = 0
    first_miss: dt.date | None = None
    posted_date_first: str | None = None
    posted_date_precision: str = "unknown"
    posted_date_last: str | None = None
    n_date_bumps: int = 0

    @property
    def latest(self) -> dict[str, Any]:
        return self.versions[-1].row

    @property
    def is_open(self) -> bool:
        return self.spells[-1].closed_at is None


@dataclass
class LifecycleResult:
    postings: list[dict[str, Any]]
    versions: list[dict[str, Any]]
    spells: list[dict[str, Any]]
    streams: list[dict[str, Any]]  # one row per (company, ats) with crawl coverage facts


def _changed_fields(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    out = []
    for f in _VERSION_FIELDS:
        a, b = old.get(f), new.get(f)
        if f == "locations":
            a = sorted(x.get("raw", "") for x in a or [])
            b = sorted(x.get("raw", "") for x in b or [])
        if a != b:
            out.append("description" if f == "description_hash" else f)
    return out


_PRECISION_RANK = {"exact": 3, "relative": 2, "at_or_before": 1, "unknown": 0}


class _Stream:
    """State machine for one (company, ats) route stream."""

    def __init__(self, company: str, ats: str, cfg: LifecycleConfig) -> None:
        self.company, self.ats, self.cfg = company, ats, cfg
        self.postings: dict[str, PostingState] = {}
        self.first_informative: dt.date | None = None
        self.last_informative: dt.date | None = None
        self.last_complete: dt.date | None = None
        self.n_days = dict.fromkeys(CrawlStatus, 0)

    def feed(self, day: CrawlDay) -> None:
        self.n_days[day.status] += 1
        if day.status not in _INFORMATIVE:
            return
        if self.first_informative is None:
            self.first_informative = day.date
        present: set[str] = set()
        for row in day.rows:
            key = row["posting_key"]
            present.add(key)
            self._observe(key, row, day.date)
        if day.status is CrawlStatus.COMPLETE:
            for key, st in self.postings.items():
                if key in present or not st.is_open:
                    continue
                st.miss_count += 1
                if st.miss_count == 1:
                    st.first_miss = day.date
                if st.miss_count >= self.cfg.close_after:
                    st.spells[-1].closed_at = st.first_miss
            self.last_complete = day.date
        self.last_informative = day.date

    def _observe(self, key: str, row: dict[str, Any], date: dt.date) -> None:
        st = self.postings.get(key)
        if st is None:
            gap = (date - self.last_complete).days if self.last_complete else 0
            st = PostingState(
                posting_key=key,
                company=self.company,
                ats=self.ats,
                spells=[Spell(1, date, date)],
                versions=[Version(1, date, row["content_hash"], "initial", [], row, date)],
                # no complete crawl before today => we cannot know it opened today
                left_truncated=self.last_complete is None,
                open_uncertainty_days=gap,
            )
            self.postings[key] = st
            self._track_posted_date(st, row)
            return
        # presence resets any pending closure
        st.miss_count, st.first_miss = 0, None
        if st.is_open:
            st.spells[-1].last_seen = date
        else:
            st.spells.append(Spell(len(st.spells) + 1, date, date))
        current = st.versions[-1]
        if row["content_hash"] != current.content_hash:
            changed = _changed_fields(current.row, row)
            backfill = current.row.get("description_hash") is None and bool(
                row.get("description_hash")
            )
            st.versions.append(
                Version(
                    len(st.versions) + 1, date, row["content_hash"],
                    "backfill" if backfill else "edit", changed, row, date,
                )
            )
        else:
            current.valid_to = date
            current.row = row  # keep the freshest non-content fields (posted_date, urls)
        self._track_posted_date(st, row)

    def _track_posted_date(self, st: PostingState, row: dict[str, Any]) -> None:
        posted = row.get("posted_date")
        precision = row.get("posted_date_precision") or "unknown"
        if not posted:
            return
        if st.posted_date_first is None or _PRECISION_RANK[precision] > _PRECISION_RANK[
            st.posted_date_precision
        ]:
            st.posted_date_first, st.posted_date_precision = posted, precision
            return
        if precision == "exact" and st.posted_date_precision == "exact":
            previous = st.posted_date_last or st.posted_date_first
            delta = (dt.date.fromisoformat(posted) - dt.date.fromisoformat(previous)).days
            if delta >= self.cfg.date_bump_days:
                st.n_date_bumps += 1  # the ATS "refreshed" the posting date in place
            st.posted_date_last = posted


def build_lifecycle(days: list[CrawlDay], config: LifecycleConfig | None = None) -> LifecycleResult:
    """Run the engine over all crawl days (any order; they are sorted by date here).

    Deterministic: the same snapshots always produce the same tables.
    """
    cfg = config or LifecycleConfig()
    streams: dict[tuple[str, str], _Stream] = {}
    latest_ats: dict[str, tuple[dt.date, str]] = {}
    for day in sorted(days, key=lambda d: (d.date, d.company)):
        stream = streams.setdefault((day.company, day.ats), _Stream(day.company, day.ats, cfg))
        stream.feed(day)
        if day.status in _INFORMATIVE:
            latest_ats[day.company] = (day.date, day.ats)

    postings: list[dict[str, Any]] = []
    versions: list[dict[str, Any]] = []
    spells: list[dict[str, Any]] = []
    stream_rows: list[dict[str, Any]] = []
    for (company, ats), stream in sorted(streams.items()):
        active = latest_ats.get(company, (None, ats))[1] == ats
        stream_rows.append(
            {
                "company": company,
                "ats": ats,
                "active_route": active,
                "first_crawl": stream.first_informative,
                "last_crawl": stream.last_informative,
                "last_complete_crawl": stream.last_complete,
                **{f"days_{s.value}": n for s, n in stream.n_days.items()},
            }
        )
        for key in sorted(stream.postings):
            st = stream.postings[key]
            postings.append(_posting_row(st, active))
            for v in st.versions:
                versions.append(
                    {
                        "posting_key": key,
                        "version_no": v.version_no,
                        "valid_from": v.valid_from,
                        "valid_to": v.valid_to,
                        "content_hash": v.content_hash,
                        "change_type": v.change_type,
                        "changed_fields": ",".join(v.changed_fields),
                        "title": v.row.get("title"),
                        "description_hash": v.row.get("description_hash"),
                    }
                )
            for sp in st.spells:
                spells.append(
                    {
                        "posting_key": key,
                        "spell_no": sp.spell_no,
                        "first_seen": sp.first_seen,
                        "last_seen": sp.last_seen,
                        "closed_at": sp.closed_at,
                    }
                )
    return LifecycleResult(postings, versions, spells, stream_rows)


def _posting_row(st: PostingState, active_route: bool) -> dict[str, Any]:
    row = st.latest
    first, last = st.spells[0], st.spells[-1]
    closed_at = last.closed_at
    if closed_at is not None:
        status = "closed"
    elif not active_route:
        status = "censored_route_change"
    else:
        status = "open"
    locs = [
        {**loc, "country": normalize_country(loc.get("country"))}
        for loc in row.get("locations") or []
    ]
    primary = locs[0] if locs else {}
    posted = st.posted_date_first
    precision = st.posted_date_precision
    first_seen = first.first_seen
    # Time origin for durations: the ATS-reported posting date when it is trustworthy and
    # not after first_seen; otherwise first_seen (only valid if not left-truncated).
    start_date: dt.date | None = first_seen
    origin_known = not st.left_truncated
    if posted and precision in ("exact", "relative"):
        posted_d = dt.date.fromisoformat(posted)
        if posted_d <= first_seen:
            start_date, origin_known = posted_d, True
    end_date = closed_at or last.last_seen
    return {
        "posting_key": st.posting_key,
        "company": st.company,
        "ats": st.ats,
        "source_id": row.get("source_id"),
        "req_id": row.get("req_id"),
        "title": row.get("title"),
        "locations": locs,
        "n_locations": len(locs),
        "city": primary.get("city"),
        "region": primary.get("region"),
        "country": primary.get("country"),
        "posted_date": posted,
        "posted_date_precision": precision,
        "employment_type": row.get("employment_type"),
        "remote": row.get("remote"),
        "department": row.get("department"),
        "apply_url": row.get("apply_url"),
        "description_hash": row.get("description_hash"),
        "first_seen": first_seen,
        "last_seen": last.last_seen,
        "closed_at": closed_at,
        "status": status,
        "pending_close": st.miss_count > 0 and closed_at is None,
        "left_truncated": st.left_truncated,
        "open_uncertainty_days": st.open_uncertainty_days,
        "close_uncertainty_days": (closed_at - last.last_seen).days if closed_at else None,
        "n_spells": len(st.spells),
        "n_versions": len(st.versions),
        "n_edits": sum(1 for v in st.versions if v.change_type == "edit"),
        "n_date_bumps": st.n_date_bumps,
        "start_date": start_date,
        "origin_known": origin_known,
        # survival triple (days): delayed entry, exit, event indicator
        "entry_days": (first_seen - start_date).days if start_date else None,
        "exit_days": (end_date - start_date).days if start_date else None,
        "event": closed_at is not None,
    }
