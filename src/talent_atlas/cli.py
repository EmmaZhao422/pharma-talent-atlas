"""``atlas`` command-line interface. Every stage is idempotent and reads only files."""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
from pathlib import Path

from talent_atlas.config import Paths

log = logging.getLogger("talent_atlas")


def _paths(args: argparse.Namespace) -> Paths:
    return Paths(Path(args.data_dir), Path(args.site_dir), Path(args.registry))


def _date(value: str | None) -> dt.date:
    return dt.date.fromisoformat(value) if value else dt.datetime.now(dt.UTC).date()


# ---------------------------------------------------------------------- commands
def cmd_crawl(args: argparse.Namespace) -> int:
    from talent_atlas.crawl import CrawlSettings, crawl_company
    from talent_atlas.http import RequestsTransport, RunBudget
    from talent_atlas.registry import load_registry
    from talent_atlas.storage.snapshots import SnapshotStore

    paths = _paths(args)
    registry = load_registry(paths.registry)
    companies = registry.enabled()
    if args.company:
        wanted = set(args.company)
        unknown = wanted - set(registry.slugs())
        if unknown:
            log.error("unknown company slug(s): %s", sorted(unknown))
            return 2
        companies = [c for c in companies if c.slug in wanted]
    if args.shard:
        index, count = (int(x) for x in args.shard.split("/"))
        companies = [c for i, c in enumerate(companies) if i % count == index]
    settings = CrawlSettings(
        request_budget=args.request_budget,
        max_details=args.max_details,
        refresh_days=args.refresh_days,
        min_interval_s=args.min_interval,
        include_gated=args.recheck_gated,
        max_seconds=args.max_seconds,
        run_budget=RunBudget(limit=args.run_request_budget) if args.run_request_budget else None,
    )
    store = SnapshotStore(paths.data_dir)
    transport = RequestsTransport()
    crawl_date = _date(args.date)
    worst = 0
    for company in companies:
        health = crawl_company(company, store, crawl_date, transport, settings)
        print(
            f"{company.slug:<22} {health.ats:<16} {health.status.value:<9} "
            f"fetched={health.fetched} total={health.reported_total} "
            f"details={health.details_fetched} pending={health.details_pending} "
            f"requests={health.requests}"
        )
        if health.status.value in {"failed"}:
            worst = 1
    # A gated or failed company is data, not a pipeline failure: exit 0 unless --strict.
    return worst if args.strict else 0


def cmd_verify_snapshots(args: argparse.Namespace) -> int:
    from talent_atlas.storage.snapshots import SnapshotStore

    report = SnapshotStore(_paths(args).data_dir).verify()
    for problem in report["problems"]:
        print(f"PROBLEM {problem}")
    print(
        f"verified {report['full']} full and {report['delta']} delta snapshots "
        f"({report['rows']} rows); {len(report['problems'])} problem(s)"
    )
    return 1 if report["problems"] else 0


def cmd_trace(args: argparse.Namespace) -> int:
    """Provenance of one posting: every crawl day of its company, whether the posting was in
    that day's snapshot, and what the lifecycle engine concluded. No network."""
    from talent_atlas.lifecycle.engine import LifecycleConfig, build_lifecycle
    from talent_atlas.pipeline import load_crawl_days
    from talent_atlas.storage.snapshots import SnapshotStore

    store = SnapshotStore(_paths(args).data_dir)
    query = args.query
    days = load_crawl_days(store)
    found: dict[str, dict] = {}
    for day in days:
        for row in day.rows:
            if query in (row["posting_key"], row.get("apply_url")) or (
                args.contains and (query in row["posting_key"] or query in str(row.get("apply_url")))
            ):
                found.setdefault(row["posting_key"], row)
    if not found:
        print(f"no posting matches {query!r} (try --contains for a substring match)")
        return 1
    if len(found) > 1:
        print(f"{len(found)} postings match; be more specific:")
        for key in sorted(found)[:20]:
            print(f"  {key}  {found[key].get('title')}")
        return 1
    key, first = next(iter(found.items()))
    company, ats = first["company"], first["ats"]
    print(f"posting_key  {key}\ntitle        {first.get('title')}\napply_url    {first.get('apply_url')}")
    print("\ncrawl day    status     runner          listed  file")
    for day in sorted((d for d in days if d.company == company), key=lambda d: d.date):
        health = store.read_health(day.date, company)
        row = next((r for r in day.rows if r["posting_key"] == key), None)
        kind = store.storage_kind(day.date, company) if hasattr(store, "storage_kind") else ""
        suffix = {"full": ".jsonl.gz", "delta": ".delta.jsonl.gz"}.get(str(kind), ".meta.json")
        listed = "yes" if row else ("-" if day.ats != ats or not day.rows else "NO")
        print(
            f"{day.date}   {day.status.value:<10} {(health.runner if health else '?'):<15} {listed:<7} "
            f"data/snapshots/{day.date}/{company}{suffix}"
            + (f"  content={row['content_hash'][:8]} description={str(row.get('description_hash'))[:8]}" if row else "")
        )
    result = build_lifecycle(days, LifecycleConfig(close_after=args.close_after))
    post = next(p for p in result.postings if p["posting_key"] == key)
    print("\nlifecycle (same engine as the published tables)")
    for field in ("status", "first_seen", "last_seen", "closed_at", "close_uncertainty_days",
                  "pending_close", "left_truncated", "posted_date", "posted_date_precision",
                  "n_versions", "n_edits", "n_page_switches", "n_returns"):
        print(f"  {field:<24} {post.get(field)}")
    for v in result.versions:
        if v["posting_key"] == key:
            print(f"  version {v['version_no']}: {v['change_type']:<11} from {v['valid_from']}  {v['changed_fields']}")
    return 0


def cmd_coverage(args: argparse.Namespace) -> int:
    import json

    from talent_atlas.registry import load_registry

    registry = load_registry(_paths(args).registry)
    print(json.dumps(registry.coverage_summary(), indent=1))
    for c in registry.companies:
        route = c.crawl_route()
        statuses = ", ".join(f"{r.ats}:{r.status.value}" for r in c.routes) or "-"
        print(f"{c.slug:<24} {c.coverage:<20} use={route.ats if route else '-':<16} [{statuses}]")
    return 0


def cmd_normalize(args: argparse.Namespace) -> int:
    from talent_atlas.pipeline import stage_normalize

    stage_normalize(_paths(args))
    return 0


def cmd_lifecycle(args: argparse.Namespace) -> int:
    from talent_atlas.pipeline import stage_lifecycle

    stage_lifecycle(_paths(args), close_after=args.close_after)
    return 0


def cmd_extract(args: argparse.Namespace) -> int:
    from talent_atlas.pipeline import stage_extract

    stage_extract(_paths(args))
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    from talent_atlas.pipeline import stage_analyze

    stage_analyze(_paths(args))
    return 0


def cmd_build_site(args: argparse.Namespace) -> int:
    from talent_atlas.pipeline import stage_build_site

    stage_build_site(_paths(args))
    return 0


def cmd_run_all(args: argparse.Namespace) -> int:
    from talent_atlas.pipeline import run_all

    paths = _paths(args)
    if args.offline:
        from talent_atlas.simulate import build_demo_snapshots

        if args.data_dir == "data":
            paths = Paths(Path("demo/data"), Path(args.site_dir), paths.registry)
        build_demo_snapshots(paths.data_dir, days=args.days, seed=args.seed)
    elif args.crawl:
        rc = cmd_crawl(args)
        if rc:
            return rc
    run_all(paths, close_after=args.close_after)
    print(f"site built in {paths.site_dir}")
    return 0


# ---------------------------------------------------------------------- parser
def _add_crawl_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--company", action="append", help="company slug (repeatable); default: all")
    p.add_argument("--shard", help="I/N: crawl only companies whose index %% N == I (CI matrix)")
    p.add_argument("--date", help="crawl date YYYY-MM-DD (default: today, UTC)")
    p.add_argument("--request-budget", type=int, default=2500, help="max HTTP requests per company")
    p.add_argument("--run-request-budget", type=int, default=12000,
                   help="max HTTP requests of this whole process, across companies (0 = no cap); "
                        "companies reached after it is spent are recorded as skipped")
    p.add_argument("--max-details", type=int, default=2000, help="max detail fetches per company")
    p.add_argument("--refresh-days", type=int, default=14, help="re-fetch details this often")
    p.add_argument("--min-interval", type=float, default=None,
                   help="seconds between requests per host (can only slow down, never speed up)")
    p.add_argument("--max-seconds", type=float, default=2700.0,
                   help="wall-clock budget per company; the detail phase stops when it is spent")
    p.add_argument("--recheck-gated", action="store_true",
                   help="also try routes marked 'gated' (one polite attempt; stops on a block)")
    p.add_argument("--strict", action="store_true", help="exit 1 if any company failed")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="atlas", description=__doc__)
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--site-dir", default="site/dist")
    parser.add_argument("--registry", default="registry/companies.yaml")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("crawl", help="fetch today's postings into data/snapshots (network)")
    _add_crawl_options(p)
    p.set_defaults(func=cmd_crawl)

    p = sub.add_parser("coverage", help="print registry coverage: N of 50 covered, by route")
    p.set_defaults(func=cmd_coverage)

    p = sub.add_parser("verify-snapshots", help="reconstruct every stored snapshot (full + delta); exit 1 on a problem")
    p.set_defaults(func=cmd_verify_snapshots)

    p = sub.add_parser("trace", help="provenance of one posting: snapshots it is in, crawl status, lifecycle")
    p.add_argument("query", help="posting_key (company:route:id) or the posting's apply_url")
    p.add_argument("--contains", action="store_true", help="match a substring of the key or URL")
    p.add_argument("--close-after", type=int, default=2)
    p.set_defaults(func=cmd_trace)

    p = sub.add_parser("normalize", help="snapshots -> observations/descriptions parquet")
    p.set_defaults(func=cmd_normalize)

    p = sub.add_parser("lifecycle", help="observations -> posting lifecycles (SCD), reposts")
    p.add_argument("--close-after", type=int, default=2)
    p.set_defaults(func=cmd_lifecycle)

    p = sub.add_parser("extract", help="structured extraction from titles and descriptions")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("analyze", help="analytics tables + DuckDB build")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("build-site", help="render the static dashboard into site/dist")
    p.set_defaults(func=cmd_build_site)

    p = sub.add_parser("run-all", help="normalize -> lifecycle -> extract -> analyze -> build-site")
    p.add_argument("--offline", action="store_true",
                   help="build a SIMULATED multi-day timeline from recorded fixtures (demo)")
    p.add_argument("--crawl", action="store_true", help="run a live crawl first")
    p.add_argument("--days", type=int, default=28, help="simulated days for --offline")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--close-after", type=int, default=2)
    _add_crawl_options(p)
    p.set_defaults(func=cmd_run_all)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
