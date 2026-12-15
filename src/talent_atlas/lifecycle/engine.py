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
* ``left_truncated``: we cannot date the opening. Either the posting was first seen before
  any complete crawl of its stream existed as a baseline, or it was first seen more than
  ``max_open_gap_days`` after the previous complete crawl (a crawl outage: it may have opened
  on any day of the gap), or it first appeared on the day of an identifier discontinuity.
  Such postings are not counted as inflow and enter duration analysis only through an
  ATS-reported posting date (delayed entry).
* Postings still open at the end of the data are **right-censored** at ``last_seen``.
  Postings of a stream that is no longer crawled (the company switched route) are censored
  with status ``censored_route_change`` instead of being closed.
* **Identifier discontinuity.** If, on one informative day, fewer than 20% of a stream's
  open postings (at least 20 of them) are present *and* at least half as many unseen ids
  appear, the site has changed its id / URL scheme (a re-platforming inside the same adapter,
  typically the generic ``jsonld`` one). The vanished ids are censored
  (``censored_id_change``), never closed, and the new ids are left-truncated: otherwise one
  migration would look like a mass closure followed by a hiring wave.
* **Stale.** An open posting that has not been observed for ``stale_after_days`` (measured
  against the end of all data) and was never confirmed closed, because its stream is gated,
  only partially crawled or capped, gets status ``stale``: it is right-censored at
  ``last_seen`` and is not counted as open.
* Closure dates are interval-censored: the first absent day is one of ``last_seen + 1 ..
  closed_at``. Durations use the mean of those candidate days (``last_seen + (width + 1) / 2``);
  with daily complete crawls the interval has width one and that is ``closed_at`` itself.
* **Mass disappearance.** If more than ``vanish_guard_ratio`` per elapsed day of the
  postings that were present on the stream's previous informative day (and at least
  ``vanish_guard_min`` of them) are missing from a *complete* crawl, that day does not count
  towards ``close_after``: a listing that sheds a tenth of its postings in one day is more
  often a listing problem (a sitemap shard that failed to regenerate, a paging change) than
  mass closure. The day is remembered as the first day of absence, so when ``close_after``
  later complete crawls confirm it, ``closed_at`` and the closure interval are exactly what
  they would have been without the guard. The price of a wrongly applied guard is one more
  day until a closure is confirmed; without it one bad listing day plus one more closes
  hundreds of live postings. Guarded days are counted per stream (``n_vanish_guards``).
* **Returns.** A posting that was missed by at least one complete crawl and then seen again
  while still open is a *return*: direct evidence that a "complete" crawl missed a live
  posting (``n_returns`` per posting and per stream; analytics/detection.py turns it into a
  detection probability).
* Content changes create a new *version*. The first arrival of a description is a
  ``backfill``, not an ``edit``. A description that changes on the same day as the posting's
  URL is a ``page_switch``: the crawler read a different page of the same posting (another
  locale, a canonical URL), which is not evidence that the employer edited anything.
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
    max_open_gap_days: int = 3  # first seen after a longer gap without a complete crawl => truncated
    stale_after_days: int = 14  # open but unobserved this long (vs. end of data) => "stale"
    discontinuity_min_open: int = 20  # id-scheme change detection needs this many open postings
    discontinuity_overlap: float = 0.2  # ... of which fewer than this share are still present
    discontinuity_new_ratio: float = 0.5  # ... while at least this many unseen ids appear
    vanish_guard_ratio: float = 0.10  # share (per elapsed day) of the previous day's postings missing
    vanish_guard_min: int = 20  # ... and at least this many of them (0 ratio disables)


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
    change_type: str  # initial / backfill / edit / page_switch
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
    censored_on: dt.date | None = None  # id discontinuity: stopped being trackable on this day
    n_returns: int = 0  # times it was missed by a complete crawl and then seen again while open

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
        self.discontinuities: list[dt.date] = []
        self.prev_present: set[str] | None = None  # keys on the previous informative day
        self.vanish_guards: list[dt.date] = []
        self.n_returns = 0

    def feed(self, day: CrawlDay) -> None:
        self.n_days[day.status] += 1
        if day.status not in _INFORMATIVE:
            return
        if self.first_informative is None:
            self.first_informative = day.date
        present = {row["posting_key"] for row in day.rows}
        truncate_new = self._detect_discontinuity(present, day.date)
        for row in day.rows:
            self._observe(row["posting_key"], row, day.date, truncate_new)
        guarded = day.status is CrawlStatus.COMPLETE and self._mass_disappearance(present, day.date)
        if guarded:
            self.vanish_guards.append(day.date)
        self.prev_present = present
        if day.status is CrawlStatus.COMPLETE:
            for key, st in self.postings.items():
                if key in present or not st.is_open or st.censored_on is not None:
                    continue
                if st.first_miss is None:
                    st.first_miss = day.date
                if guarded:
                    continue  # remembered as the first absent day, but not counted yet
                st.miss_count += 1
                if st.miss_count >= self.cfg.close_after:
                    st.spells[-1].closed_at = st.first_miss
        if day.status is CrawlStatus.COMPLETE:
            self.last_complete = day.date
        self.last_informative = day.date

    def _mass_disappearance(self, present: set[str], date: dt.date) -> bool:
        cfg = self.cfg
        if not self.prev_present or cfg.vanish_guard_ratio <= 0 or self.last_informative is None:
            return False
        vanished = sum(1 for k in self.prev_present if k not in present)
        # the tolerated share grows with the days since the previous look: after a weekend
        # or an outage several days of ordinary closures arrive at once
        gap = max(1, (date - self.last_informative).days)
        return (
            vanished >= cfg.vanish_guard_min
            and vanished > cfg.vanish_guard_ratio * gap * len(self.prev_present)
        )

    def _detect_discontinuity(self, present: set[str], date: dt.date) -> bool:
        """True if today's ids are (almost) disjoint from the open postings while a similar
        number of unseen ids shows up: an id / URL scheme change, not closures + new hiring."""
        cfg = self.cfg
        open_keys = [k for k, st in self.postings.items() if st.is_open and st.censored_on is None]
        if len(open_keys) < cfg.discontinuity_min_open:
            return False
        still = sum(1 for k in open_keys if k in present)
        unseen = sum(1 for k in present if k not in self.postings)
        if still >= cfg.discontinuity_overlap * len(open_keys):
            return False
        if unseen < cfg.discontinuity_new_ratio * len(open_keys):
            return False
        for k in open_keys:
            if k not in present:
                st = self.postings[k]
                st.censored_on = date
                st.miss_count, st.first_miss = 0, None
        self.discontinuities.append(date)
        return True

    def _observe(
        self, key: str, row: dict[str, Any], date: dt.date, truncate_new: bool = False
    ) -> None:
        st = self.postings.get(key)
        if st is None:
            gap = (date - self.last_complete).days if self.last_complete else 0
            st = PostingState(
                posting_key=key,
                company=self.company,
                ats=self.ats,
                spells=[Spell(1, date, date)],
                versions=[Version(1, date, row["content_hash"], "initial", [], row, date)],
                # no complete crawl before today, a long gap since the last one, or an id
                # discontinuity today => we cannot know that it opened today
                left_truncated=(
                    self.last_complete is None or gap > self.cfg.max_open_gap_days or truncate_new
                ),
                open_uncertainty_days=gap,
            )
            self.postings[key] = st
            self._track_posted_date(st, row)
            return
        # presence resets any pending closure (and un-censors an id that came back)
        if st.is_open and st.first_miss is not None:
            st.n_returns += 1
            self.n_returns += 1
        st.miss_count, st.first_miss = 0, None
        st.censored_on = None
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
            # Another page of the same posting was read (locale variant, canonical URL): the
            # text differs because the page differs, which says nothing about an edit.
            page_switch = (
                "description" in changed
                and bool(current.row.get("apply_url"))
                and current.row.get("apply_url") != row.get("apply_url")
            )
            kind = "backfill" if backfill else "page_switch" if page_switch else "edit"
            st.versions.append(
                Version(len(st.versions) + 1, date, row["content_hash"], kind, changed, row, date)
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
    informative = [s.last_informative for s in streams.values() if s.last_informative]
    data_end = max(informative) if informative else None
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
                "n_vanish_guards": len(stream.vanish_guards),
                "last_vanish_guard": stream.vanish_guards[-1] if stream.vanish_guards else None,
                "n_returns": stream.n_returns,
                "n_discontinuities": len(stream.discontinuities),
                "last_discontinuity": stream.discontinuities[-1] if stream.discontinuities else None,
            }
        )
        for key in sorted(stream.postings):
            st = stream.postings[key]
            postings.append(_posting_row(st, active, data_end, cfg))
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


def _posting_row(
    st: PostingState,
    active_route: bool,
    data_end: dt.date | None = None,
    cfg: LifecycleConfig | None = None,
) -> dict[str, Any]:
    cfg = cfg or LifecycleConfig()
    row = st.latest
    first, last = st.spells[0], st.spells[-1]
    closed_at = last.closed_at
    if closed_at is not None:
        status = "closed"
    elif st.censored_on is not None:
        status = "censored_id_change"
    elif not active_route:
        status = "censored_route_change"
    elif data_end is not None and (data_end - last.last_seen).days >= cfg.stale_after_days:
        status = "stale"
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
    # Exit age. A closure is known only up to the interval (last_seen, closed_at]; with daily
    # complete crawls that is one day. After a crawl gap it is wider and the midpoint is used
    # (taking the upper end would lengthen every duration that ends in an outage).
    exit_days: float | None = None
    if start_date is not None:
        if closed_at is not None:
            # the first absent day is one of last_seen+1 .. closed_at (width values): mean of
            # those is last_seen + (width + 1) / 2, which is closed_at itself when width == 1
            width = (closed_at - last.last_seen).days
            exit_days = (last.last_seen - start_date).days + (width + 1) / 2.0
        else:
            exit_days = float((last.last_seen - start_date).days)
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
        "pending_close": st.first_miss is not None and closed_at is None,
        "left_truncated": st.left_truncated,
        "open_uncertainty_days": st.open_uncertainty_days,
        "close_uncertainty_days": (closed_at - last.last_seen).days if closed_at else None,
        "n_spells": len(st.spells),
        "n_versions": len(st.versions),
        "n_edits": sum(1 for v in st.versions if v.change_type == "edit"),
        "n_page_switches": sum(1 for v in st.versions if v.change_type == "page_switch"),
        "n_returns": st.n_returns,
        "n_date_bumps": st.n_date_bumps,
        "start_date": start_date,
        "origin_known": origin_known,
        # survival triple (days): delayed entry, exit, event indicator
        "entry_days": float((first_seen - start_date).days) if start_date else None,
        "exit_days": exit_days,
        "event": closed_at is not None,
    }
