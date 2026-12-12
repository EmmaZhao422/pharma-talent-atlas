#!/usr/bin/env python
"""Markdown summary of the latest crawl day for the GitHub Actions run page.

    python scripts/crawl_summary.py [--data-dir data] [--date YYYY-MM-DD] >> "$GITHUB_STEP_SUMMARY"

States coverage as it is: how many of the registry's companies have a complete crawl today,
how many were gated, failed, partial or have no permitted route, and how many have no record
at all (their shard did not finish). Exit code is always 0: a gated host is data.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
from pathlib import Path

from talent_atlas.registry import load_registry
from talent_atlas.storage.snapshots import SnapshotStore


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--registry", default="registry/companies.yaml")
    ap.add_argument("--date")
    args = ap.parse_args()
    store = SnapshotStore(Path(args.data_dir))
    dates = store.dates()
    if not dates:
        print("## Crawl summary\n\nNo snapshots found.")
        return 0
    date = dt.date.fromisoformat(args.date) if args.date else dates[-1]
    registry = load_registry(args.registry)
    by_status: dict[str, list[str]] = collections.defaultdict(list)
    rows = []
    postings = details = pending = requests = 0
    for company in registry.companies:
        health = store.read_health(date, company.slug)
        if health is None:
            if company.crawl_route() is None:
                by_status["no permitted route"].append(company.slug)
            else:
                by_status["no record (not crawled / shard did not finish)"].append(company.slug)
            continue
        by_status[health.status.value].append(company.slug)
        postings += health.fetched
        details += health.details_fetched
        pending += health.details_pending
        requests += health.requests
        if health.status.value != "complete":
            note = "; ".join(health.notes)[:160].replace("|", "/")
            rows.append(f"| {company.slug} | {health.ats} | {health.status.value} | {health.fetched} | {note} |")
    n = len(registry.companies)
    print(f"## Crawl {date}: complete for {len(by_status.get('complete', []))} of {n} companies\n")
    print("| Status | Companies |\n|---|---|")
    for status in ("complete", "partial", "gated", "failed", "skipped", "no permitted route",
                   "no record (not crawled / shard did not finish)"):
        if by_status.get(status):
            print(f"| {status} | {len(by_status[status])} |")
    print(f"\n{postings} postings listed, {details} detail pages fetched, {pending} descriptions pending, "
          f"{requests} HTTP requests.\n")
    if by_status.get("gated"):
        print(f"**Gated today** (recorded, not worked around): {', '.join(by_status['gated'])}\n")
    if rows:
        print("| Company | Route | Status | Listed | Notes |\n|---|---|---|---|---|")
        print("\n".join(rows))
    print("\nOnly a `complete` crawl is evidence that a missing posting has closed. "
          "Numbers on the site describe the companies that could be read, not the top 50.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
