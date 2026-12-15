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
    RunBudget,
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
    churn_guard_ratio: float = 0.2  # < this share of yesterday's ids still present => "partial"
    max_detail_failures: int = 15  # consecutive failed detail pages before the phase stops
    max_seconds: float = 2700.0  # wall-clock budget per company; details stop when it is spent
    # A list token that changes for more than this share of yesterday's described postings on
    # one day is a site-wide regeneration stamp (a sitemap whose <lastmod> is "today" on every
    # URL), not evidence that the postings changed: it must not trigger a full re-fetch.
    volatile_token_share: float = 0.5
    volatile_token_min: int = 20
    # Note only: when more than this share of yesterday's postings (and at least
    # vanish_guard_min of them) is missing from a complete enumeration, the health record says
    # so. The lifecycle engine applies the same rule to the snapshots themselves and does not
    # count such a day towards a closure until later crawls confirm it.
    vanish_guard_ratio: float = 0.10
    vanish_guard_min: int = 20
    # One counter for the whole process, across companies (None = no run-wide cap).
    run_budget: RunBudget | None = None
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
    stubs: list[Posting],
    previous: dict[str, Posting],
    crawl_date: dt.date,
    refresh_days: int,
    *,
    volatile_token_share: float = 0.5,
    volatile_token_min: int = 20,
    notes: list[str] | None = None,
) -> tuple[dict[str, Posting], list[str]]:
    """Decide which postings need a detail fetch today.

    Returns ``(base_records, fetch_queue)`` where ``base_records`` holds the record to store
    if no fetch happens and ``fetch_queue`` is ordered by priority:
    new or list-changed postings, then never-described ones, then stale details (oldest first).

    **Volatile list tokens.** Several career sites regenerate their sitemap every day and
    stamp every URL with that day's ``<lastmod>``. Read naively, every posting "changed" every
    day and every detail page is fetched again every day (about 5,000 pointless requests a
    day on the first two scheduled crawls, see docs/reviews/2026-12-14-round2.md). If the list
    hash changed for more than ``volatile_token_share`` of the already-described postings
    (at least ``volatile_token_min``) and the token is the only list field that changed, it is
    treated as a regeneration stamp: those postings are carried forward and only the normal
    ``refresh_days`` cycle re-reads them. The number of stale refreshes per day is capped at
    twice the even share ``n / refresh_days`` (at least 20), so a refresh wave is spread out.
    """
    base: dict[str, Posting] = {}
    new_or_changed: list[str] = []
    backfill: list[str] = []
    stale: list[tuple[dt.date, str]] = []
    token_only: list[str] = []  # described; the list token is the only list field that changed
    described = 0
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
            described += 1
            # list view changed: keep the old enriched record (and its old list_hash, so the
            # refetch stays queued) until the detail is actually refetched
            base[sid] = prev
            new_or_changed.append(sid)
            same_but_token = stub.model_copy(update={"list_token": prev.list_token})
            if (
                stub.list_token != prev.list_token
                and same_but_token.compute_list_hash() == prev.list_hash
            ):
                token_only.append(sid)
        else:
            described += 1
            base[sid] = _carry_forward(stub, prev)
            if prev.detail_date is None or (crawl_date - prev.detail_date).days >= refresh_days:
                stale.append((prev.detail_date or dt.date.min, sid))
    if len(token_only) >= volatile_token_min and len(token_only) > volatile_token_share * described:
        volatile = set(token_only)
        new_or_changed = [sid for sid in new_or_changed if sid not in volatile]
        stub_by_id = {p.source_id: p for p in stubs}
        for sid in token_only:
            prev = previous[sid]
            base[sid] = _carry_forward(stub_by_id[sid], prev)
            if prev.detail_date is None or (crawl_date - prev.detail_date).days >= refresh_days:
                stale.append((prev.detail_date or dt.date.min, sid))
        if notes is not None:
            notes.append(
                f"volatile list token: {len(token_only)} of {described} described postings carry a "
                "new list token today; treated as a site-wide regeneration stamp, not as edits "
                f"(details are re-read on the {refresh_days}-day refresh cycle instead)"
            )
    refresh_cap = max(20, -(-2 * len(stubs) // max(1, refresh_days)))
    queue = new_or_changed + backfill + [sid for _, sid in sorted(stale)][:refresh_cap]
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
    if settings.run_budget is not None and settings.run_budget.exhausted:
        # Not crawled today: no information, so the lifecycle engine infers nothing from it.
        health.notes.append(
            f"not crawled: the run-wide request budget of {settings.run_budget.limit} was "
            "already spent by the companies before this one"
        )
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
        postings = _run(adapter, route, store, health, settings, started)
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
        min_interval_s=interval,
        request_budget=route.request_budget or settings.request_budget,
        run_budget=settings.run_budget,
    )
    return PoliteClient(transport, cfg)


def _run(
    adapter: Adapter,
    route: Route,
    store: SnapshotStore,
    health: CrawlHealth,
    settings: CrawlSettings,
    started: float | None = None,
) -> list[Posting]:
    crawl_date = health.crawl_date
    result = adapter.list_postings()
    health.notes.extend(result.notes)
    health.reported_total = result.reported_total
    health.fetched = len(result.postings)

    prev_date, prev_rows = store.latest_rows_before(adapter.company.slug, crawl_date, route.ats)
    previous = {r["source_id"]: Posting.from_snapshot_row(r) for r in prev_rows}

    # ---- completeness -------------------------------------------------------------
    # "complete" is a strong claim: it lets the lifecycle engine treat absence as evidence.
    # Everything below can only take that claim away.
    status = CrawlStatus.COMPLETE
    if result.reported_total:
        health.completeness = round(health.fetched / result.reported_total, 4)
        if health.completeness < settings.completeness_tolerance:
            status = CrawlStatus.PARTIAL
            health.notes.append(
                f"incomplete enumeration: fetched {health.fetched} of {result.reported_total}"
            )
    if health.fetched == 0:
        # Zero postings is never recorded as "complete, nothing open": an empty sitemap, an
        # error page with HTTP 200 or a changed URL scheme all look exactly like this.
        status = CrawlStatus.PARTIAL
        health.notes.append(
            "empty enumeration: recorded as partial, never as 'zero postings' "
            "(absence on this day is not evidence of closure)"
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
    if len(previous) >= settings.drop_guard_min and result.postings:
        still = sum(1 for p in result.postings if p.source_id in previous)
        if still < settings.churn_guard_ratio * len(previous):
            status = CrawlStatus.PARTIAL
            health.notes.append(
                f"identifier discontinuity: only {still} of {len(previous)} ids from {prev_date} "
                "are present; the site probably changed its URL / id scheme. Treated as partial."
            )
    if previous and result.postings:
        present = {p.source_id for p in result.postings}
        vanished = sum(1 for sid in previous if sid not in present)
        if (
            vanished >= settings.vanish_guard_min
            and vanished > settings.vanish_guard_ratio * len(previous)
        ):
            health.notes.append(
                f"vanish guard: {vanished} of {len(previous)} postings listed on {prev_date} are "
                "missing today. The lifecycle engine does not count today towards their closure "
                "until later crawls confirm it (a real mass closure is confirmed, an unstable "
                "listing is not)"
            )
    cap = route.config.get("listing_cap")
    if cap and health.fetched >= int(cap):
        status = CrawlStatus.PARTIAL
        health.notes.append(
            f"capped listing: the source lists at most {cap} postings, so a posting that drops "
            "out of the list has not necessarily closed. Recorded as partial on purpose."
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
    # A second run on the same day (manual re-run, retry after a failure) must not fetch every
    # detail page again: what today's snapshot already holds counts as known.
    known = dict(previous)
    for row in store.read_rows(crawl_date, adapter.company.slug):
        if row.get("ats") == route.ats and row.get("description_hash"):
            known[row["source_id"]] = Posting.from_snapshot_row(row)
    records, queue = plan_details(
        stubs, known, crawl_date, settings.refresh_days,
        volatile_token_share=settings.volatile_token_share,
        volatile_token_min=settings.volatile_token_min,
        notes=health.notes,
    )
    stub_by_id = {p.source_id: p for p in stubs}
    if health.gated:  # back off completely: no detail requests after a block
        queue = []
    failures_in_a_row = 0
    deadline = started + settings.max_seconds if started is not None else None
    for sid in queue[: settings.max_details]:
        if deadline is not None and time.monotonic() > deadline:
            health.notes.append(
                f"detail phase stopped: time budget of {settings.max_seconds:g} s per company spent"
            )
            break
        stub = stub_by_id[sid]
        try:
            records[sid] = adapter.fetch_detail(stub)
            health.details_fetched += 1
            failures_in_a_row = 0
        except (Blocked, CircuitOpen) as exc:
            health.gated = health.gated or isinstance(exc, Blocked)
            health.notes.append(f"detail phase stopped ({type(exc).__name__}): {exc}")
            break
        except BudgetExceeded as exc:
            scope = "run-wide " if "run-wide" in str(exc) else ""
            health.notes.append(f"detail phase stopped: {scope}request budget exhausted")
            break
        except RobotsDisallowed as exc:
            health.notes.append(f"detail phase stopped: robots.txt disallow ({exc.url})")
            break
        except (HttpError, ValueError, KeyError, TypeError) as exc:
            log.debug("detail failed for %s: %s", sid, exc)
            failures_in_a_row += 1
            if sum(1 for n in health.notes if n.startswith("detail error")) < 5:
                health.notes.append(f"detail error for {sid}: {type(exc).__name__}: {exc}"[:300])
            if failures_in_a_row >= settings.max_detail_failures:
                # the markup changed or the site is soft-blocking: stop asking
                health.notes.append(
                    f"detail phase stopped: {failures_in_a_row} consecutive detail pages failed"
                )
                break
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
