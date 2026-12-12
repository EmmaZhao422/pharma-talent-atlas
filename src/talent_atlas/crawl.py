"""Crawl orchestration: one company-day at a time.

For each company the crawl (1) enumerates postings through the selected route, (2) checks
completeness against the ATS-reported total, (3) fetches detail pages for new / changed /
stale postings under a request budget, carrying everything else forward from the previous
snapshot, and (4) writes the snapshot, new description texts and a crawl-health record.

Failure semantics matter more than success semantics here: a gated (403 / 429 / challenge
page), failed or partial crawl is recorded as such, and the lifecycle engine never infers a
posting closure from it.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import time
from dataclasses import dataclass

from talent_atlas.adapters import get_adapter_class
from talent_atlas.adapters.base import Adapter, AdapterConfigError
from talent_atlas.http import (
    Blocked,
    BudgetExceeded,
    CircuitOpen,
    ClientConfig,
    HttpError,
    PoliteClient,
    RobotsDisallowed,
    Transport,
)
from talent_atlas.models import CrawlHealth, CrawlStatus, Posting
from talent_atlas.registry import Company, Route
from talent_atlas.storage.snapshots import SnapshotStore

log = logging.getLogger(__name__)


@dataclass
class CrawlSettings:
    request_budget: int = 2500  # hard cap on HTTP requests per company per run
    max_details: int = 2000  # cap on detail fetches per company per run
    refresh_days: int = 14  # re-fetch a posting's detail at least this often (edit detection)
    completeness_tolerance: float = 0.98  # fetched/reported_total needed for "complete"
    drop_guard_ratio: float = 0.5  # a sudden drop below this share of yesterday => "partial"
    drop_guard_min: int = 20
    min_interval_s: float | None = None  # override the adapter default (never below it)
    runner: str = ""
    include_gated: bool = False  # re-check gated routes with a normal, polite request

    def resolved_runner(self) -> str:
        if self.runner:
            return self.runner
        return "github-actions" if os.environ.get("GITHUB_ACTIONS") == "true" else "local"


def detect_runner() -> str:
    return CrawlSettings().resolved_runner()


def _carry_forward(stub: Posting, prev: Posting) -> Posting:
    """Reuse yesterday's enriched record for a posting whose list view did not change."""
    return prev.model_copy(update={"list_hash": stub.list_hash, "list_token": stub.list_token})


def plan_details(
    stubs: list[Posting], previous: dict[str, Posting], crawl_date: dt.date, refresh_days: int
) -> tuple[dict[str, Posting], list[str]]:
    """Decide which postings need a detail fetch today.

    Returns ``(base_records, fetch_queue)`` where ``base_records`` holds the record to store
    if no fetch happens and ``fetch_queue`` is ordered by priority:
    new or list-changed postings, then never-described ones, then stale details (oldest first).
    """
    base: dict[str, Posting] = {}
    new_or_changed: list[str] = []
    backfill: list[str] = []
    stale: list[tuple[dt.date, str]] = []
    for stub in stubs:
        sid = stub.source_id
        prev = previous.get(sid)
        if prev is None:
            base[sid] = stub
            new_or_changed.append(sid)
        elif prev.description_hash is None:
            # never described: keep the fresh stub (it may have better list fields)
            base[sid] = stub
            backfill.append(sid)
        elif prev.list_hash != stub.list_hash:
            # list view changed: keep the old enriched record (and its old list_hash, so the
            # refetch stays queued) until the detail is actually refetched
            base[sid] = prev
            new_or_changed.append(sid)
        else:
            base[sid] = _carry_forward(stub, prev)
            if prev.detail_date is None or (crawl_date - prev.detail_date).days >= refresh_days:
                stale.append((prev.detail_date or dt.date.min, sid))
    queue = new_or_changed + backfill + [sid for _, sid in sorted(stale)]
    return base, queue


def crawl_company(
    company: Company,
    store: SnapshotStore,
    crawl_date: dt.date,
    transport: Transport,
    settings: CrawlSettings | None = None,
    *,
    client: PoliteClient | None = None,
) -> CrawlHealth:
    """Crawl one company for ``crawl_date`` and persist the result. Never raises for
    network-level problems: they are encoded in the returned :class:`CrawlHealth`."""
    settings = settings or CrawlSettings()
    started = time.monotonic()
    route = company.crawl_route(include_gated=settings.include_gated)
    health = CrawlHealth(
        company=company.slug,
        ats=route.ats if route else "none",
        crawl_date=crawl_date,
        status=CrawlStatus.SKIPPED,
        runner=settings.resolved_runner(),
        started_at=dt.datetime.now(dt.UTC).replace(microsecond=0),
    )
    if route is None:
        health.notes.append(f"no permitted route (coverage={company.coverage})")
        store.write(health, None)
        return health

    try:
        adapter_cls = get_adapter_class(route.ats)
        client = client or _make_client(adapter_cls, route, transport, settings)
        adapter = adapter_cls(company, route, client, crawl_date)
    except AdapterConfigError as exc:
        health.status = CrawlStatus.FAILED
        health.notes.append(str(exc))
        store.write(health, None)
        return health

    postings: list[Posting] | None = None
    try:
        postings = _run(adapter, route, store, health, settings)
    except Blocked as exc:
        health.status = CrawlStatus.GATED
        health.gated = True
        health.notes.append(f"gated: {exc}. Backing off; not working around it.")
    except RobotsDisallowed as exc:
        health.status = CrawlStatus.SKIPPED
        health.notes.append(f"robots.txt disallows this route: {exc}")
    except (HttpError, ValueError, KeyError, TypeError) as exc:
        health.status = CrawlStatus.FAILED
        health.notes.append(f"{type(exc).__name__}: {exc}")

    stats = client.stats
    health.requests, health.retries, health.http_errors = stats.requests, stats.retries, stats.http_errors
    health.duration_s = round(time.monotonic() - started, 1)
    kept = store.write(health, postings)
    if not kept:
        log.info("%s: kept the existing better snapshot for %s", company.slug, crawl_date)
    log.info(
        "%s [%s] %s fetched=%s total=%s details=%s pending=%s requests=%s",
        company.slug, route.ats, health.status.value, health.fetched, health.reported_total,
        health.details_fetched, health.details_pending, health.requests,
    )
    return health


def _make_client(
    adapter_cls: type[Adapter], route: Route, transport: Transport, settings: CrawlSettings
) -> PoliteClient:
    interval = max(
        adapter_cls.default_min_interval_s,
        route.min_interval_s or 0.0,
        settings.min_interval_s or 0.0,
    )
    cfg = ClientConfig(
        min_interval_s=interval, request_budget=route.request_budget or settings.request_budget
    )
    return PoliteClient(transport, cfg)


def _run(
    adapter: Adapter,
    route: Route,
    store: SnapshotStore,
    health: CrawlHealth,
    settings: CrawlSettings,
) -> list[Posting]:
    crawl_date = health.crawl_date
    result = adapter.list_postings()
    health.notes.extend(result.notes)
    health.reported_total = result.reported_total
    health.fetched = len(result.postings)

    prev_date, prev_rows = store.latest_rows_before(adapter.company.slug, crawl_date, route.ats)
    previous = {r["source_id"]: Posting.from_snapshot_row(r) for r in prev_rows}

    # ---- completeness -------------------------------------------------------------
    status = CrawlStatus.COMPLETE
    if result.reported_total:
        health.completeness = round(health.fetched / result.reported_total, 4)
        if health.completeness < settings.completeness_tolerance:
            status = CrawlStatus.PARTIAL
            health.notes.append(
                f"incomplete enumeration: fetched {health.fetched} of {result.reported_total}"
            )
    if (
        len(previous) >= settings.drop_guard_min
        and health.fetched < settings.drop_guard_ratio * len(previous)
    ):
        status = CrawlStatus.PARTIAL
        health.notes.append(
            f"drop guard: {health.fetched} postings vs {len(previous)} on {prev_date}; "
            "treated as partial (a real drop is confirmed by the next crawl)"
        )
    if any("budget exhausted" in n for n in result.notes):
        status = CrawlStatus.PARTIAL
    if any(n.startswith("incomplete sitemap") for n in result.notes):
        status = CrawlStatus.PARTIAL
    if any(n.startswith("gated during enumeration") for n in result.notes):
        status = CrawlStatus.PARTIAL
        health.gated = True
    health.status = status

    # ---- details --------------------------------------------------------------------
    stubs = [p.model_copy(update={"list_hash": p.compute_list_hash()}) for p in result.postings]
    if adapter.list_has_description:
        return stubs
    records, queue = plan_details(stubs, previous, crawl_date, settings.refresh_days)
    stub_by_id = {p.source_id: p for p in stubs}
    if health.gated:  # back off completely: no detail requests after a block
        queue = []
    for sid in queue[: settings.max_details]:
        stub = stub_by_id[sid]
        try:
            records[sid] = adapter.fetch_detail(stub)
            health.details_fetched += 1
        except (Blocked, CircuitOpen) as exc:
            health.gated = health.gated or isinstance(exc, Blocked)
            health.notes.append(f"detail phase stopped ({type(exc).__name__}): {exc}")
            break
        except BudgetExceeded:
            health.notes.append("detail phase stopped: request budget exhausted")
            break
        except RobotsDisallowed as exc:
            health.notes.append(f"detail phase stopped: robots.txt disallow ({exc.url})")
            break
        except (HttpError, ValueError, KeyError, TypeError) as exc:
            log.debug("detail failed for %s: %s", sid, exc)
            if sum(1 for n in health.notes if n.startswith("detail error")) < 5:
                health.notes.append(f"detail error for {sid}: {type(exc).__name__}: {exc}"[:300])
    out = list(records.values())
    health.details_pending = sum(1 for p in out if p.description_hash is None)
    return out


def crawl_all(
    companies: list[Company],
    store: SnapshotStore,
    crawl_date: dt.date,
    transport: Transport,
    settings: CrawlSettings | None = None,
) -> list[CrawlHealth]:
    """Crawl several companies sequentially (each has its own client, budget and breaker)."""
    return [crawl_company(c, store, crawl_date, transport, settings) for c in companies]
