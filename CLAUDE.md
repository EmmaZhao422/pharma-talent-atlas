# CLAUDE.md - working notes for Claude Code sessions in this repository

Pharma Talent Atlas: polite crawler + longitudinal database of pharma job postings.
Owner: Emma Zhao (GitHub `EmmaZhao422`). First version written 2026-12-12.

## Commands

```
pip install -e ".[dev]"      # once
pytest                        # full suite incl. offline end-to-end (about 1 min)
pytest -m "not e2e"           # fast unit tests
ruff check .                  # lint (CI runs this)
atlas run-all --offline       # SIMULATED demo -> demo/data + site/dist (no network)
atlas coverage                # registry: N of 50 covered, by route
atlas crawl --company vertex  # live crawl of one company (network!)
atlas run-all                 # rebuild data/derived + site/dist from data/
make coverage dictionary      # regenerate docs/coverage.md, coverage_bias.md, data_dictionary.md
make audit                    # personal-data audit of committed data + atlas verify-snapshots
python scripts/validation_report.py   # tag precision with Wilson intervals from the judged CSV
```

## Layout

```
src/talent_atlas/
  models.py        Posting, CrawlHealth, CrawlStatus (the contract between stages)
  http.py          PoliteClient: robots, rate limit, retries, budget, breaker, Blocked
  robots.py        RFC 9309 matcher (stdlib robotparser is wrong for real sites)
  registry.py      Company / Route / RouteStatus; registry/companies.yaml loader
  adapters/        one class per route type; structured.py = JSON-LD + microdata parser
  crawl.py         orchestration: list -> completeness -> detail plan -> write
  storage/         snapshots (git scraping; delta-encoded, hash-checked), DescriptionStore, FeatureStore
  privacy_audit.py detectors behind scripts/audit_personal_data.py (CI gate)
  lifecycle/       engine.py (SCD, closure rule, truncation), reposts.py (MinHash)
  extract/         boilerplate, classify, ontology, requirements, salary, fightin_words, topics,
                   vocab (public term vocabulary; term sets replace text for corpus statistics),
                   scope (segment: pharma / non_pharma / unclear; evergreen requisitions)
  analytics/       survival, flows, geography, shifts, similarity, coverage_bias, detection
                   (capture-history detection rate, closure-rule sensitivity, closure flags)
  pipeline.py      stage_* functions; build_database (DuckDB)
  schema.py        data dictionary = source of truth for table columns
  site/            build.py (JSON contract), templates/, static/ (vanilla JS, no CDN)
  replay.py        runs adapters offline against tests/fixtures (tests + demo)
  simulate.py      SIMULATED demo timeline (clearly labelled)
registry/companies.yaml   50 companies, routes with status + evidence
data/snapshots/DATE/{company}.jsonl.gz + .meta.json   committed
data/features/            committed (derived facts per description)
data/descriptions/        NOT committed (see docs/legal_ethics.md)
data/derived/, site/dist/, demo/   build outputs, never committed
```

## Rules that must not be broken

1. **Never add evasion.** No proxies, IP rotation, browser-like or spoofed User-Agents,
   headless browsers, cookie/JS-challenge solving, or a switch to ignore robots.txt. A 403,
   repeated 429 or challenge page means `gated`: back off, record it, stop. If asked to
   "make the blocked sites work", the answer is another permitted route or asking the
   company. This applies to local runs exactly as to CI.
2. **No personal data.** Do not parse recruiter / hiring-manager fields. Anything new that
   stores text must go through `textutil.clean_description` (PII scrub). Never commit a raw
   third-party payload without running `scripts/audit_personal_data.py` on it: the first
   commit did, twice. A new adapter needs an adversarial test in `tests/test_privacy.py`.
3. **No description text in git or on the site.** Only derived fields and `apply_url`.
   Whatever needs text must be derived in `extract.pipeline.describe_text` and stored in
   `data/features`; nothing downstream may read `data/descriptions` (there is a test that a
   text-free rebuild is identical). CI has no text.
4. **Never fabricate data.** Real payloads live in `tests/fixtures/` (recorded with
   `scripts/fetch_fixture.py`); anything synthetic is named/labelled synthetic or
   simulated. The demo writes to `demo/`, never to `data/`.
5. **A non-complete crawl is not evidence of absence.** Any change to `crawl.py` or
   `lifecycle/engine.py` must keep: closures only after N consecutive *complete* crawls; an
   empty, capped or id-discontinuous enumeration is never "complete", and a complete crawl
   that lost more than 10% of yesterday's postings does not count until confirmed. Run
   `tests/test_lifecycle_adversarial.py` and `tests/test_round2.py` after touching either.
8. **A code push never crawls.** `crawl.yml` runs on schedule and manual dispatch only; one
   crawl per company per day. `site.yml` rebuilds and publishes without crawling.
6. **Stages are deterministic and idempotent.** Same snapshots -> byte-identical Parquet
   (there is a test). No timestamps or random seeds in derived tables.
7. **Keep `schema.py`, `docs/data_dictionary.md` and `docs/data_contract.md` in sync** with
   code changes (tests compare the first two with the built tables).

## How to...

- **Add a company:** add an entry to `registry/companies.yaml` with a route (`ats`,
  `config`), `status: untested` and `evidence`. Check robots.txt first. Run
  `atlas --data-dir /tmp/try crawl --company SLUG --max-details 3`, inspect the snapshot,
  then set `status: ok` + `checked_on`. Regenerate `docs/coverage.md`.
- **Add an ATS adapter:** subclass `adapters.base.Adapter` (`list_postings`,
  `fetch_detail`), register it in `adapters/__init__.py`, record real payloads under
  `tests/fixtures/<ats>/`, add a `FixtureCase` in `replay.py` and assertions in
  `tests/test_adapters.py`. Sitemap + JSON-LD sites usually need no code, only config.
- **Change the ontology:** edit `resources/ontology.yaml`, bump
  `extract.pipeline.EXTRACTOR_VERSION`, add a test for any new trap
  (`tests/test_extraction_review.py`). Re-extraction needs the local description text; rows
  whose text is gone keep their old version. After a material change, judge a fresh sample
  (`scripts/draw_validation_sample.py`) and report it; do not quote old precision figures.
- **Debug a route:** read `data/snapshots/<date>/<company>.meta.json` notes first.

## Conventions

Python 3.11+, type hints everywhere, ruff (line length 100), pydantic v2 models at
boundaries, pandas inside analytics, no network in tests, no new heavy dependencies without
a reason. Commit messages: `feat|fix|docs|test|data|chore: ...`.

## Things the first scheduled crawls taught (do not unlearn)

- A sitemap `<lastmod>` is often the day the sitemap was generated. Never let a list token
  alone trigger a refetch of everything (`plan_details`, volatile-token rule).
- "Complete" for a sitemap route means the sitemap was read, not that it is complete. Look
  at the `detection` table before trusting a company's closures or inflow.
- Do not publish an estimate because the code can compute one: survival output is gated on
  risk-set size, events and days of record (`pipeline.MIN_*`). Empty-state text on the site
  must match the number of crawl days (`NEEDS` in `app.js`, the notices in the templates).
- The overview reads `data/overview.json`; do not go back to one fetch per company.

## Known weak spots (start here when improving)

See `docs/reviews/2026-12-14-round2.md` and `docs/reviews/2026-12-12-round1.md` (what two
independent reviews found, fixed and left open), `docs/build_report_2026-12-12.md` and
`docs/roadmap.md`: labels judged only by an AI, unvalidated skill / therapeutic-area tags,
unvalidated segment and evergreen rules (`extract/scope.py`), partial multilingual
extraction, Novartis teaser descriptions (flagged, not fixable from that route), Abbott's
unstable listing, crawl times that drift by hours, no terms of use read. (The git history
was rewritten on 2026-12-14/15 to remove personal data; see `docs/legal_ethics.md`.)
