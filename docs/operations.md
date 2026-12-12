# Operations: running the crawl

## Scheduled (GitHub Actions)

`.github/workflows/crawl.yml` runs daily at 05:17 UTC, on manual dispatch (optionally for
one company) and when crawler code or the registry changes on `main`.

1. Six matrix shards crawl disjoint sets of companies (`atlas crawl --shard i/6`), so two
   jobs never talk to the same host. A workflow-level concurrency group prevents
   overlapping runs.
2. Each shard extracts derived features from the descriptions it holds, then uploads its
   snapshot and feature files as an artifact.
3. One final job merges the artifacts, commits `data/snapshots` and `data/features`,
   rebuilds every derived table with `atlas run-all`, and publishes `site/dist` to the
   `gh-pages` branch with the built-in `GITHUB_TOKEN`. No secrets are needed.

One-time repository settings: *Settings → Actions → General → Workflow permissions →
Read and write*; *Settings → Pages → Deploy from branch → gh-pages / root*.

A gated or failed company does not fail the workflow. It is written to that company's
`.meta.json` and shown on the dashboard's crawl-health table. Check that table (or
`docs/coverage.md`) weekly.

## Running locally

```
pip install -e .
atlas crawl                      # every company with a permitted route
atlas crawl --company vertex     # one company
atlas run-all                    # rebuild tables + site from data/
./scripts/push_snapshots.sh      # commit + push data/snapshots and data/features
```

The local run is the same code with the same rules: same User-Agent, same robots.txt
checks, same rate limits, and the same stop-on-challenge behaviour. If a host gates the
client, the result is `gated` wherever the command runs.

To schedule it on a Mac, a launchd agent (`~/Library/LaunchAgents/org.atlas.crawl.plist`)
that runs once a day:

```
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>org.atlas.crawl</string>
  <key>WorkingDirectory</key><string>/path/to/pharma-talent-atlas</string>
  <key>ProgramArguments</key>
  <array><string>/bin/zsh</string><string>-lc</string>
         <string>.venv/bin/atlas crawl &amp;&amp; ./scripts/push_snapshots.sh</string></array>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>7</integer><key>Minute</key><integer>10</integer></dict>
  <key>StandardOutPath</key><string>/tmp/atlas-crawl.log</string>
  <key>StandardErrorPath</key><string>/tmp/atlas-crawl.log</string>
</dict></plist>
```

`launchctl load ~/Library/LaunchAgents/org.atlas.crawl.plist`. On Linux use cron:
`10 7 * * * cd /path/to/pharma-talent-atlas && .venv/bin/atlas crawl && ./scripts/push_snapshots.sh`.

Do not run the scheduled workflow and a local crawl for the same company on the same day:
they would double the load on that host. If both happen, the store keeps the better crawl
(complete beats partial beats gated/failed) for that company-day.

## Budgets and pacing

| Setting | Default | Flag |
|---|---|---|
| Seconds between requests per host | 2 (Workday 6; larger robots.txt `Crawl-delay` wins) | `--min-interval` (can only slow down) |
| HTTP requests per company per run | 2,500 | `--request-budget` |
| Detail pages per company per run | 2,000 | `--max-details` |
| Description refresh interval | 14 days | `--refresh-days` |
| 429 handling | wait >= 30 s (or `Retry-After`), retry once, then `gated` | — |

A company with more postings than the daily detail budget (J&J has about 1,400 distinct
English job pages, larger sites more) is backfilled over several days; `details_pending`
shows the backlog.

## When a route breaks

1. Read the notes in `data/snapshots/<date>/<company>.meta.json`.
2. `gated`: do nothing clever. Leave it, re-check occasionally with
   `atlas crawl --company X --recheck-gated` (one polite attempt), look for another route
   the site offers (robots.txt sitemaps, JSON-LD job pages), or ask the company.
3. `failed` with "no schema.org JobPosting": the page layout changed. Save the page with
   `scripts/fetch_fixture.py`, add it under `tests/fixtures/`, fix the adapter, add a test.
4. Tenant moved (Workday hosts change, e.g. `wd5` to `wd115`): update `registry/companies.yaml`
   from the apply links on the company's own career site.
5. Update the route's `status`, `checked_on` and `evidence` in the registry and regenerate
   `docs/coverage.md`.

## Repository growth

Measured on the first crawl (2026-12-12; current figures are regenerated in
`docs/coverage.md`): 21,643 postings cost 3.2 MB of gzip-compressed snapshot rows, about
150 bytes per posting per day. Roughly a third of that is hash values, which do not
compress. At the current coverage that is about 3.2 MB per day, **about 1.2 GB per year**
of daily snapshots, and proportionally more if coverage grows. Features cost about 50 bytes
per *new* description (0.9 MB for 18,929). Description text (about 1.4 KB each compressed,
26 MB on day one, not committed) grows slowly afterwards because it is stored once per
content hash.

About 1 GB per year is workable for the first year but is the main operational debt of
this design. Planned mitigation (roadmap, not built): write only new or changed rows each
day plus a list of unchanged ids (most postings do not change from one day to the next), or
roll snapshots older than 90 days into monthly archives attached to GitHub Releases while
keeping the lifecycle tables, which are a compressed representation of the same
information. Until then, use `actions/checkout` with the default shallow clone.
