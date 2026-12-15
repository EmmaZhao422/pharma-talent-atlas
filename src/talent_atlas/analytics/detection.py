"""How reliable is "absent from a complete crawl"? Detection probability, closure-rule
sensitivity and an audit of observed closures (review round 2, 2026-12-14).

The closure rule rests on one assumption: a *complete* crawl lists every open posting. For
31 of the 33 covered routes "complete" only means "the whole sitemap was read", and a
sitemap can silently omit live postings. This module measures that from the capture
histories the snapshots already hold, in the spirit of capture-recapture (Cormack 1964;
Jolly 1965; Seber 1965):

* A posting that is present on some crawl *before* day ``t`` and on some crawl *after* it
  was alive on day ``t`` (barring a close-and-reopen under the same id, which the sources do
  not do within days). On a complete crawl of day ``t`` it is either listed (detected) or
  not (missed). The share detected, pooled over the interior complete days of a route
  stream, estimates the per-crawl detection probability ``p`` of that route. This is the
  recapture probability of the Cormack-Jolly-Seber model, estimated only from individuals
  known to be alive, so it does not depend on the closure rate.
* A live posting is wrongly closed under "absent from N complete crawls in a row" with
  probability ``(1 - p)^N`` if misses are independent between days, and with probability up
  to ``1 - p`` if a miss persists (the same sitemap shard stays broken). Both are reported:
  the truth lies between them and the data of a few days cannot say where.

Everything here is a pure function of crawl days or of the lifecycle tables.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Iterable
from dataclasses import replace
from typing import Any

import pandas as pd

from talent_atlas.lifecycle.engine import CrawlDay, LifecycleConfig, build_lifecycle
from talent_atlas.models import CrawlStatus

DETECTION_COLUMNS = [
    "company", "ats", "complete_days", "interior_days", "known_alive", "missed",
    "detection_rate", "miss_rate", "miss_rate_low", "miss_rate_high", "open_postings",
    "false_closures_per_day_independent", "false_closures_per_day_persistent",
    "new_postings", "new_with_older_posted_date", "unstable_listing",
]
SENSITIVITY_COLUMNS = [
    "company", "close_after", "vanish_guard", "posting_days", "closed", "pending_close",
    "reopened", "closures_per_1000_posting_days",
]
CLOSURE_FLAGS = ("none", "never_described", "relisted", "unstable_listing")
# A route whose complete crawls miss more than this share of postings known to be alive
# has an unreliable listing: its closures are flagged, not trusted.
UNSTABLE_MISS_RATE = 0.01
UNSTABLE_MIN_MISSED = 5


def wilson_interval(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for a binomial share ``k / n`` (0, 1 for ``n == 0``)."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def detection_by_stream(days: Iterable[CrawlDay], close_after: int = 2) -> pd.DataFrame:
    """Per route stream: detection probability of a complete crawl, from capture histories.

    ``known_alive`` counts posting-days: for every complete crawl that has an informative
    crawl before and after it, the postings present on both sides. ``missed`` are those not
    listed on the day itself. ``false_closures_per_day_*`` scale the two bounds of the
    false-closure probability (see module docstring) by the stream's latest listing size.
    """
    streams: dict[tuple[str, str], list[CrawlDay]] = {}
    for day in days:
        if day.status in (CrawlStatus.COMPLETE, CrawlStatus.PARTIAL):
            streams.setdefault((day.company, day.ats), []).append(day)
    rows: list[dict[str, Any]] = []
    for (company, ats), seq in sorted(streams.items()):
        seq = sorted(seq, key=lambda d: d.date)
        present = [{r["posting_key"] for r in d.rows} for d in seq]
        seen_before: list[set[str]] = []
        acc: set[str] = set()
        for s in present:
            seen_before.append(set(acc))
            acc |= s
        seen_after: list[set[str]] = [set() for _ in seq]
        acc = set()
        for i in range(len(seq) - 1, -1, -1):
            seen_after[i] = set(acc)
            acc |= present[i]
        known = missed = interior = 0
        for i, d in enumerate(seq):
            if d.status is not CrawlStatus.COMPLETE or i in (0, len(seq) - 1):
                continue
            alive = seen_before[i] & seen_after[i]
            interior += 1
            known += len(alive)
            missed += len(alive - present[i])
        # second, independent sign of a leaky listing: "new" postings whose employer-reported
        # posting date is two or more days older than the day they first appeared, although
        # the stream had been crawled before
        first_seen: dict[str, dt.date] = {}
        first_row: dict[str, dict[str, Any]] = {}
        for d in seq:
            for r in d.rows:
                if r["posting_key"] not in first_seen:
                    first_seen[r["posting_key"]] = d.date
                    first_row[r["posting_key"]] = r
        start = seq[0].date
        new = [k for k, day in first_seen.items() if day > start]
        older = 0
        for k in new:
            r = first_row[k]
            if not r.get("posted_date") or r.get("posted_date_precision") != "exact":
                continue
            posted = dt.date.fromisoformat(str(r["posted_date"])[:10])
            if (first_seen[k] - posted).days >= 2:
                older += 1
        lo, hi = wilson_interval(missed, known)
        q = missed / known if known else None
        stock = len(present[-1])
        rows.append(
            {
                "company": company,
                "ats": ats,
                "complete_days": sum(1 for d in seq if d.status is CrawlStatus.COMPLETE),
                "interior_days": interior,
                "known_alive": known,
                "missed": missed,
                "detection_rate": round(1 - q, 5) if q is not None else None,
                "miss_rate": round(q, 5) if q is not None else None,
                "miss_rate_low": round(lo, 5) if known else None,
                "miss_rate_high": round(hi, 5) if known else None,
                "open_postings": stock,
                "false_closures_per_day_independent": (
                    round(stock * q**close_after, 3) if q is not None else None
                ),
                "false_closures_per_day_persistent": round(stock * q, 3) if q is not None else None,
                "new_postings": len(new),
                "new_with_older_posted_date": older,
                "unstable_listing": bool(
                    q is not None and missed >= UNSTABLE_MIN_MISSED and q > UNSTABLE_MISS_RATE
                ),
            }
        )
    return pd.DataFrame(rows, columns=DETECTION_COLUMNS)


def closure_sensitivity(
    days: list[CrawlDay],
    close_after_values: tuple[int, ...] = (1, 2, 3),
    config: LifecycleConfig | None = None,
) -> pd.DataFrame:
    """Closures under ``close_after`` = 1, 2, 3, with and without the mass-disappearance
    guard: how much of the closure count is the rule rather than the labour market.

    ``reopened`` counts closed spells that were followed by another spell of the same
    posting: closures the data later contradicted. A rule that closes on one absence
    (N = 1) reopens the most; the difference between rules is the price of each choice.
    ``posting_days`` is the exposure (sum over days of the postings listed that day), so
    the rate is comparable between companies and over time.
    """
    base = config or LifecycleConfig()
    exposure: dict[str, int] = {}
    for d in days:
        if d.status in (CrawlStatus.COMPLETE, CrawlStatus.PARTIAL):
            exposure[d.company] = exposure.get(d.company, 0) + len(d.rows)
    rows: list[dict[str, Any]] = []
    for n in close_after_values:
        for guard in (True, False):
            cfg = replace(
                base, close_after=n, vanish_guard_ratio=base.vanish_guard_ratio if guard else 0.0
            )
            result = build_lifecycle(days, cfg)
            closed_spells: dict[str, int] = {}
            for sp in result.spells:
                if sp["closed_at"] is not None:
                    closed_spells[sp["posting_key"]] = closed_spells.get(sp["posting_key"], 0) + 1
            per: dict[str, dict[str, int]] = {}
            for p in result.postings:
                c = per.setdefault(p["company"], {"closed": 0, "pending": 0, "reopened": 0})
                n_closed = closed_spells.get(p["posting_key"], 0)
                c["closed"] += n_closed
                c["pending"] += int(bool(p["pending_close"]))
                # every closed spell that is not the posting's last one was reopened
                c["reopened"] += n_closed - int(p["status"] == "closed") if n_closed else 0
            total = {"closed": 0, "pending": 0, "reopened": 0}
            for company in sorted(per):
                for k in total:
                    total[k] += per[company][k]
                rows.append(_sens_row(company, n, guard, exposure.get(company, 0), per[company]))
            rows.append(_sens_row("(all)", n, guard, sum(exposure.values()), total))
    return pd.DataFrame(rows, columns=SENSITIVITY_COLUMNS)


def _sens_row(company: str, n: int, guard: bool, days: int, c: dict[str, int]) -> dict[str, Any]:
    return {
        "company": company,
        "close_after": n,
        "vanish_guard": guard,
        "posting_days": days,
        "closed": c["closed"],
        "pending_close": c["pending"],
        "reopened": c["reopened"],
        "closures_per_1000_posting_days": round(1000 * c["closed"] / days, 3) if days else None,
    }


_NORM_RE = re.compile(r"[^a-z0-9]+")


def _norm_title(title: Any) -> str:
    return _NORM_RE.sub(" ", str(title or "").lower()).strip()


def closure_flags(
    postings: list[dict[str, Any]],
    repost_targets: set[str],
    unstable_streams: set[tuple[str, str]],
    relist_window_days: int = 7,
) -> dict[str, str]:
    """Why an observed closure may not be the end of a job. One flag per closed posting:

    ``never_described``   its detail page was never read (it answered 404 / 410 or was still
                          queued): it was listed, but may have been dead before the first crawl;
    ``relisted``          a posting with the same title at the same place appeared under a new
                          id within ``relist_window_days`` of the closure (or the repost
                          detector linked one to it): the job went on, the id changed;
    ``unstable_listing``  its route's complete crawls demonstrably miss live postings
                          (:data:`UNSTABLE_MISS_RATE`), so absence is weak evidence there;
    ``none``              nothing known against it. Still not a hire.

    The first matching flag in that order is kept.
    """
    newer: dict[tuple[str, str, str], list[dt.date]] = {}
    for p in postings:
        key = (p["company"], _norm_title(p.get("title")), str(p.get("city") or ""))
        newer.setdefault(key, []).append(p["first_seen"])
    out: dict[str, str] = {}
    for p in postings:
        if p.get("status") != "closed":
            continue
        closed_at, last_seen = p["closed_at"], p["last_seen"]
        key = (p["company"], _norm_title(p.get("title")), str(p.get("city") or ""))
        twin = any(
            last_seen < day <= closed_at + dt.timedelta(days=relist_window_days)
            for day in newer.get(key, [])
            if day != p["first_seen"]
        )
        if not p.get("description_hash"):
            flag = "never_described"
        elif twin or p["posting_key"] in repost_targets:
            flag = "relisted"
        elif (p["company"], p["ats"]) in unstable_streams:
            flag = "unstable_listing"
        else:
            flag = "none"
        out[p["posting_key"]] = flag
    return out
