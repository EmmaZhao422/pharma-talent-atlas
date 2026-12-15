# Operations: running the crawl

## Scheduled (GitHub Actions)

`.github/workflows/crawl.yml` runs daily at 05:17 UTC and on manual dispatch (optionally for
one company). **It has no push trigger**: a code push never starts a crawl. (The first
version had one, and the first push re-crawled every host a few hours after the local first
crawl.) Workflow permissions are declared in the YAML: read-only by default, `contents:
write` only for the job that commits and the job that publishes.

1. `crawl` (6 matrix shards, read-only): each shard crawls a disjoint set of companies
   (`atlas crawl --shard i/6 --max-seconds 2400`), so two jobs never talk to the same host; a
   workflow-level concurrency group prevents overlapping runs. The shard derives the
   features of the descriptions it fetched (facts, term sets, sketches), runs the
   personal-data audit and `atlas verify-snapshots` on what it is about to hand over, and
   uploads snapshot + feature files as an artifact. Description text never leaves the runner
   except into the Actions cache.
2. `commit` (write): merges the artifacts, runs the audit and the snapshot verification on
   the whole tree, writes the coverage summary to the run page
   (`scripts/crawl_summary.py`), commits `data/snapshots` and `data/features` and pushes
   (rebase and retry). It runs when some shards failed, and does **not** run when the run
   was cancelled.
3. `publish`: calls `.github/workflows/site.yml`, which rebuilds every derived table from
   the committed data with `atlas run-all`, audits `site/dist` and publishes it to the
   `gh-pages` branch with the built-in `GITHUB_TOKEN`. The same workflow runs on pushes that
   touch the code, the registry or the data. It never crawls. No secrets are needed.

Because every published number is computed from committed files (section 3 of the
methodology), the site built by CI and the site built on a machine that holds the description
text are identical. The description cache only matters when the extractor changes: postings
whose text is still cached are re-extracted, the others keep the facts of the older
extractor version (`extractor_version` says which).

One-time repository settings: *Settings → Pages → Deploy from branch → gh-pages / root*.
(*Actions → Workflow permissions* may stay on read-only: the workflows ask for what they
need.)

**When hosts gate the runner.** A gated or failed company does not fail the workflow. It is
written to that company's `.meta.json`, counted in the run summary ("complete for N of 50
companies", with the gated ones named) and shown on the dashboard's crawl-health table. If
GitHub's address ranges are gated by most hosts on some day, the run is green and says so in
numbers; nothing is closed, because only complete crawls are evidence of absence, and after
14 days without an observation a company's postings are shown as `stale`, not open. Check
the summary or `docs/coverage.md` weekly.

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
they would repeat the enumeration on that host. If both happen, the second run fetches only
detail pages the first one did not (what the day's snapshot already holds counts as known),
and the store keeps the better crawl (complete beats partial beats gated/failed).

## Budgets and pacing

| Setting | Default | Flag |
|---|---|---|
| Seconds between requests per host | 2 (Workday 6; larger robots.txt `Crawl-delay` wins) | `--min-interval` (can only slow down) |
| HTTP requests per company per run | 2,500 | `--request-budget` |
| HTTP requests per process, across companies | 12,000 (5,000 per shard in CI, so 30,000 per scheduled run) | `--run-request-budget` (0 = no cap) |
| Detail pages per company per run | 2,000 | `--max-details` |
| Description refresh interval | 14 days | `--refresh-days` |
| Wall-clock time per company | 45 min (40 in CI); the detail phase stops, the backlog waits for tomorrow | `--max-seconds` |
| Consecutive unreadable detail pages | 15, then the detail phase stops | `CrawlSettings.max_detail_failures` |
| robots.txt `Crawl-delay` | honoured in full; above 60 s the host is not crawled | `ClientConfig.max_crawl_delay_s` |
| 429 handling | wait >= 30 s (or `Retry-After`), retry once, then `gated` | — |

**Run-wide cap.** `RunBudget` is one counter shared by every client of a crawl process.
When it is spent, the company in progress stops fetching details (its enumeration stays
valid) and every company after it is recorded as `skipped` with a note: no data for the
day, and the lifecycle engine infers nothing from it. The first full crawl needed 19,310
requests; an ordinary day should need about 2,500.

**Volatile list tokens.** Sanofi, Takeda, CSL, Amgen, AstraZeneca, Jazz and (partly)
Abbott regenerate their sitemap daily and stamp every URL with that day's `<lastmod>`. The
first two scheduled crawls read this as "every posting changed" and fetched about 5,000
detail pages a day that had not changed, which also kept Abbott and Amgen from ever
clearing their backlog inside the time budget. `plan_details` now treats a list token that
changes for more than half of the already-described postings on one day as a regeneration
stamp: nothing is refetched because of it, and descriptions are re-read on the 14-day
refresh cycle (at most twice the even daily share per day). A real edit at such a site is
therefore seen with up to 14 days' delay, as documented for every site. The health record
carries a note when the rule applies.

**One crawl date per run.** The date is taken once (job `plan`) and passed to every shard
and to the commit message. A run that crosses midnight UTC is filed under the day it
started. The scheduler does not start runs on time (05:17 UTC was 19:57 and 22:43 on the
first two days), so crawl days are not 24 hours apart; if a run starts after midnight UTC
a calendar day is skipped and two runs may fall on one date (the second then reuses the
first's detail pages and replaces its snapshot only if it is at least as good).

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

The first version stored every row of every company every day: 21,643 postings cost 3.2 MB
of gzip-compressed rows on the first crawl, about 150 bytes per posting-day, **about 1.2 GB
per year** at today's coverage.

Since the 2026-12-12 review a company-day is stored as a **delta** against the company's
previous stored day (added rows, removed keys, changed fields), with a full snapshot at
least every 7 days per company; see the module docstring of `storage/snapshots.py` for the
format. Reading is transparent (`SnapshotStore.read_rows`), both the base and the result
are hash-checked on every read, every delta is read back right after it is written, and
`atlas verify-snapshots` (`make audit`, CI) reconstructs every stored company-day.

What to expect: in the test-suite's simulated history (3% daily arrivals, 3% departures, 7%
refreshed detail dates) the delta store is more than three times smaller than the full one.
With one full snapshot a week the yearly figure should be roughly 250 to 350 MB instead of
1.2 GB; the real ratio will be known after the first weeks and is printed by
`make coverage`. If that is still too much, raise `FULL_EVERY_DAYS` (longer chains, same
safety checks) or move full snapshots older than 90 days to release archives.

Features cost about 300 bytes per *new* description (5.0 MB for 16,794 on day one: tags,
the term set over the 4,000-term vocabulary and a 64-byte sketch), and nothing for a
description that is already known. Description text (about 1.4 KB each compressed, 26 MB on
day one, not committed) grows slowly because it is stored once per content hash.
