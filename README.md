# Pharma Talent Atlas

A polite crawler and longitudinal database of job postings from the 50 largest pharma
companies. It takes a daily snapshot of each company's public postings, works out when
every posting opened, changed and closed, and tags what each one asks for: function,
seniority, modality, techniques, therapeutic area, site.

The point is the time dimension. A single scrape tells you what is open today. A daily
record tells you how long research roles stay open compared with commercial ones, when a
company starts asking for radiopharmaceutical chemists, and which sites are growing. Hiring
is one of the few R&D signals that is public and early.

> **Status (2026-12-14): three crawl days.** The scheduled crawl ran on GitHub's runners on
> 2026-12-13 and 2026-12-14; no host gated them, and the same 33 routes were complete on all
> three days. That is enough to list what is open and what appeared since the first crawl
> (the dashboard's "New and closed" page). It is not enough for durations, weekly series or
> shift tests, and the site says so on each of those pages. Read
> [Honest limitations](#honest-limitations) before using any number.
>
> Two independent reviews have been done by AI agents, none by a person. The first
> ([`docs/reviews/2026-12-12-round1.md`](docs/reviews/2026-12-12-round1.md)) found personal
> data in committed files, a robots.txt parsing bug and tags that were wrong one time in
> four. The second ([`docs/reviews/2026-12-14-round2.md`](docs/reviews/2026-12-14-round2.md))
> checked the first real scheduled crawls: about 5,000 needless requests a day to seven
> sites, one listing that drops live postings, duration "medians" published from a handful
> of postings, and 491 description "edits" that were only a different page of the same
> posting. Each report says what was fixed and what is still open.

## Who it is for

- Students and researchers who want posting-level data with documented methods rather than
  a count from a job board.
- Anyone curious which skills pharma R&D actually asks for, by company and over time.
- Future maintainers (including AI coding assistants): see [`CLAUDE.md`](CLAUDE.md).

Related earlier work by the same author:
[cs-career-map](https://github.com/EmmaZhao422/cs-career-map) counts which skills job
postings ask for, from public company job boards. This project is independent of it and
adds the lifecycle (time) dimension and a pharma-specific ontology.

## What is covered today

**34 of the 50 companies have a permitted route; 33 of them complete a full crawl every
day and one (AstraZeneca) has a capped listing** (20,999 postings listed on 2026-12-14;
22,524 not yet confirmed closed; 21,938 of all tracked postings with the description
analysed). 16 companies have no route:
their only known route answers with a bot challenge, is disallowed by robots.txt, or was
not found. Missing companies include Pfizer, Gilead, Regeneron, Biogen and Vertex, so
nothing here describes "the top 50" as a whole. The per-company table, with what the latest crawl actually returned, is
generated in [`docs/coverage.md`](docs/coverage.md) and shown on the dashboard.

| Route | Companies | How |
|---|---|---|
| Career-site sitemap + schema.org JobPosting JSON-LD (`jsonld`, `phenom`) | 20 | robots.txt-listed sitemaps, one page fetch per new posting |
| SuccessFactors career site (`successfactors`) | 11 | sitemap + microdata job pages |
| Eightfold public job API (`eightfold`) | 2 | Teva, BMS |
| Workday CXS API (`workday`) | 0 | adapter written and tested on real payloads, but every tenant tried was gated (Vertex throttled a full enumeration after ~10 requests); not crawled |
| Greenhouse job-board API (`greenhouse`) | 1 | Kyowa Kirin North America |

## Architecture

```mermaid
flowchart LR
  subgraph crawl["atlas crawl (daily, polite)"]
    R[registry/companies.yaml<br/>routes + status + evidence] --> A[ATS adapters<br/>workday, eightfold, greenhouse, lever,<br/>smartrecruiters, jsonld, phenom,<br/>successfactors, icims]
    A --> C[PoliteClient<br/>robots.txt, 1 req / 2 s / host,<br/>backoff, budget, gate detection]
  end
  C --> S[(data/snapshots/DATE/<br/>company.jsonl.gz + .meta.json)]
  C --> D[(data/descriptions/<br/>text once per hash<br/>NOT committed)]
  S --> L[lifecycle<br/>first/last seen, closure after N<br/>complete crawls, versions,<br/>reposts via MinHash]
  D --> X[extract<br/>boilerplate, function + seniority,<br/>ontology, degree/years, pay,<br/>Fightin' Words]
  L --> X
  X --> F[(data/features/<br/>derived facts, committed)]
  L --> AN[analyze<br/>velocity, stock/flow, Kaplan-Meier,<br/>HHI, shift alerts, similarity]
  X --> AN
  AN --> DB[(data/derived/*.parquet<br/>atlas.duckdb)]
  DB --> W[build-site<br/>site/dist: JSON contract +<br/>static dashboard + CSV/Parquet]
  W --> P[gh-pages]
```

Storage is "git scraping": every crawl day adds small, byte-deterministic files, and the
git history is the dataset's history. A company-day is stored as a delta against the
previous day (a full snapshot at least weekly, hash-checked on every read). Derived tables
are rebuilt from scratch on every run and are never committed.

## Quickstart

```bash
git clone https://github.com/EmmaZhao422/pharma-talent-atlas && cd pharma-talent-atlas
python -m venv .venv && source .venv/bin/activate      # Python 3.11+
pip install -e ".[dev]"

pytest                       # about 440 tests, no network (about 1 min)
atlas run-all --offline      # SIMULATED 28-day demo -> demo/data and site/dist (about 15 s)
python -m http.server -d site/dist 8000     # open http://localhost:8000
```

The offline demo is labelled as simulated everywhere (banner, `simulated: true`). It uses
three synthetic companies plus a handful of real postings parsed from the recorded
fixtures, on an invented timeline.

Working with the real data:

```bash
atlas coverage               # which companies have a permitted route
atlas run-all                # rebuild data/derived + site/dist from the committed data (about 1 min)
make audit                   # personal-data / credential audit + snapshot verification
atlas crawl --company teva   # live crawl of one company (network; be considerate)
duckdb data/derived/atlas.duckdb "select company, count(*) from open_postings group by 1 order by 2 desc"
```

A worked question, "which companies are hiring for radioligand therapy right now, and
where?" (answers are for the covered companies only, and a mention is not a requirement):

```bash
duckdb data/derived/atlas.duckdb "
  select company, sum(postings) as open_postings, sum(in_title) as in_title,
         string_agg(city || ' (' || postings || ')', ', ' order by postings desc) as sites
  from modality_sites where concept_id = 'radiopharmaceutical'
  group by 1 order by 2 desc"
```

On the dashboard the same question is the Postings page with "radioligand" in the search
box (it searches titles and modality labels); the `modality_sites` download has the table.

CLI stages (`atlas --help`): `crawl`, `coverage`, `verify-snapshots`, `normalize`,
`lifecycle`, `extract`, `analyze`, `build-site`, `run-all`. Every stage after `crawl` reads
and writes files only, is idempotent and deterministic.

`atlas run-all` on a fresh clone gives exactly the tables and the site that the crawling
machine gets, although the description text is not in the repository: everything that needs
text is derived once, at crawl time, and committed as facts (`data/features/`).

## The dashboard

`site/dist/` is a static site (no server, no CDN): overview with coverage and crawl health,
a page per company, a "New and closed" page (postings first seen in the last 48 hours,
filterable by function, modality, company and country; new and closed per day; how far a
closure can be trusted), a function/modality explorer with weekly series, posting-duration
curves, distinctive terms, a posting table with filters for location, seniority, degree, modality and first-seen
date that links to the original postings,
CSV/Parquet downloads and the methodology. The JSON files it reads are specified in
[`docs/data_contract.md`](docs/data_contract.md), so the front end can be redesigned
without touching the pipeline.

## Methods in one paragraph each

Full detail, formulas and references: [`docs/methodology.md`](docs/methodology.md).

- **Lifecycle.** A posting is closed only after it is missing from two consecutive
  *complete* crawls of its company. A complete crawl that has lost more than a tenth of
  yesterday's postings does not count until later crawls confirm it, and how often a
  complete crawl misses a live posting is measured per route from capture histories
  (99.7% detected overall; 96.8% at the one unstable listing). Partial, failed, gated, empty and capped crawls are
  never evidence of absence. Postings already open on the first crawl, or first seen after
  a crawl outage, are flagged as left-truncated; postings still open are right-censored; an
  id-scheme change is a discontinuity, not a mass closure. The engine is tested against a
  ground-truth simulation (`tests/test_lifecycle_adversarial.py`).
- **Reposts.** A new id whose description is near-identical (Jaccard on 5-word shingles,
  MinHash LSH for candidates) to a recently closed posting at the same site is linked to it
  and not counted as new demand.
- **Extraction.** Rules plus a TF-IDF logistic model for function family; a regex ontology
  for modalities, skills and therapeutic areas with boilerplate removal, negation filtering
  and guards against industry lists and company blurbs; degree, years-of-experience and
  pay-range parsers; weighted log-odds with an informative Dirichlet prior (Monroe,
  Colaresi & Quinn 2008) for distinctive terms, with cluster-bootstrap intervals.
- **Analytics.** Weekly velocity, stock/flow accounting, Kaplan-Meier durations with
  delayed entry and log-rank tests, site concentration (HHI), share-based demand index with
  exact Poisson rate tests and Benjamini-Hochberg control, TF-IDF cosine similarity between
  companies, and a coverage-bias report (post-stratified shares and worst-case bounds for
  what the missing companies could change: [`docs/coverage_bias.md`](docs/coverage_bias.md)).

## How to add a company

1. Find a route the site offers to automated clients: check `robots.txt`, look for a
   sitemap of job pages, view a job page's source for `application/ld+json` with
   `"@type": "JobPosting"`.
2. Add it to `registry/companies.yaml`:

   ```yaml
   - slug: example-bio
     name: Example Bio
     routes:
       - ats: jsonld                 # or phenom / successfactors / greenhouse / lever / ...
         config:
           sitemaps: ["https://careers.example.com/sitemap.xml"]
           url_pattern: "/jobs/\\d+"
           id_pattern: "/jobs/(\\d+)"
         status: untested
         evidence: "robots.txt allows /jobs/; sitemap lists job pages"
   ```
3. Try it into a scratch directory:
   `atlas --data-dir /tmp/try crawl --company example-bio --max-details 3`, read
   `/tmp/try/snapshots/<date>/example-bio.meta.json`, then set `status: ok` and
   `checked_on`.
4. `make coverage` and commit.

## How to add an ATS

Subclass `talent_atlas.adapters.base.Adapter` (`list_postings`, optionally `fetch_detail`),
register it in `adapters/__init__.py`, record real payloads with
`scripts/fetch_fixture.py` into `tests/fixtures/<ats>/`, add a `FixtureCase` in
`replay.py` and assertions in `tests/test_adapters.py`. Most career sites need no new
code: the generic `jsonld` adapter handles any site with a sitemap and JobPosting markup.

## Honest limitations

- **Postings are not hires.** A posting can be cancelled, filled internally, kept open as
  a talent pipeline, or cover several hires. A closure is not a hire.
- **Coverage is partial and biased.** 16 of 50 companies are missing, mostly those whose
  only route is a gated Workday tenant, plus most hiring in Japan and China. Some covered
  sitemaps are capped (AstraZeneca lists exactly 500 URLs, so it is recorded as partial and
  will never yield closures or durations) or cover a whole conglomerate (Abbott, Bayer,
  Merck KGaA); 1,300 postings are plasma-centre staff at CSL and Grifols (their own function
  family). Novartis descriptions are truncated teasers. A share shown as 16% among covered
  postings could be anywhere from 12% to 37% for all 50 (`docs/coverage_bias.md`).
- **No history before 2026-12-12.** Duration and trend analyses need months of daily data.
  The 195 closures recorded so far all happened within two days of the first crawl; 28 of
  them carry a warning flag (page never read, or re-listed under a new id), and the count
  depends on the rule: 1,468 if one absence closed a posting, 195 under the rule in use.
- **"Complete" mostly means "the whole sitemap was read".** A sitemap can omit live
  postings. Abbott's did: 48 postings vanished for a day and came back, and 164 of its 265
  "new" ids were dated earlier by Abbott itself. Its flows are labelled unreliable.
- **Crawl days are not 24 hours apart.** GitHub starts the scheduled run 14 to 17 hours
  late, at a different hour each day.
- **Tags are machine-made and validated only by an AI.** A reviewer model read 60 sampled
  real postings: 76% of function tags, 88% of seniority tags, 79% of lowest-degree tags and
  64% of modality tags were right. After the systematic errors were fixed, a fresh sample of
  40 scored 92%, 97%, 97% and 81% (95% intervals about +/- 10 to 20 points, see
  `docs/methodology.md` section 3.2). Nobody has measured what the tags miss, skill and
  therapeutic-area tags are unvalidated, and no person has checked any label. One
  description in five is not English and is tagged only partially.
- **Evergreen and duplicate postings** inflate counts; reposts and multi-location copies
  are detected heuristically, not perfectly. Standing "talent community" requisitions (92
  on 2026-12-14) and postings of non-pharma businesses at the four conglomerate sites
  (2,304, with 3,507 more that could not be placed) are tagged by unvalidated keyword rules
  and can be filtered out on the Postings page; they are still in every headline count.
- **ATS quirks.** Description edits are detected with up to 14 days' delay; some sources
  give no posting date; location parsing is heuristic.
- **Access can change.** A site can start gating or change its markup on any day; the
  crawl-health table is the place to notice.

## Legal and ethical stance

Short version; the policy and its open questions are in
[`docs/legal_ethics.md`](docs/legal_ethics.md) (not legal advice).

- Public postings only. No logins, no applications, no account creation.
- robots.txt is honoured per URL, including `Crawl-delay`.
- One honest User-Agent with a contact URL; at most one request every two seconds per
  host; hard request budgets.
- **A bot challenge, 429 or 403 is a stop sign.** The route is recorded as `gated` and
  left alone. There is no proxy, IP-rotation, browser-impersonation or challenge-solving
  code in this repository, and there should never be.
- No personal data: recruiter and hiring-manager fields are not read, e-mail addresses,
  phone numbers and contact names are scrubbed from text at ingest (best effort), and CI
  fails if `scripts/audit_personal_data.py` finds any in committed or published files.
  The first commit did contain some (a recruiter's name in a probe response, a contact name
  and phone number in a recorded page). It was removed from the tree, and on 2026-12-14/15
  the git history was rewritten at the owner's request to remove it as well (earlier commit
  hashes were remapped; limits of that are in `docs/legal_ethics.md`).
- No site's terms of use have been read. robots.txt compliance is not terms compliance.
- Description text is not republished: it is neither committed to this repository nor shown
  on the site. Derived tags and a link to the original posting are.
- Takedown or exclusion requests: open an
  [issue](https://github.com/EmmaZhao422/pharma-talent-atlas/issues).

## Who did what

- **Emma Zhao** (Duke University undergraduate) conceived and directs the project and owns
  the repository.
- **Claude (an AI model by Anthropic)** wrote the initial code, tests, registry conversion
  and documentation at Emma's direction on 2026-12-12, in one session. A separate AI
  research pass produced the company/ATS registry and background notes in `docs/research/`.
  A third, independent AI pass reviewed the result the same day, judged the validation
  samples and made the fixes listed in `docs/reviews/2026-12-12-round1.md`. A fourth AI
  pass on 2026-12-14 reviewed the first scheduled crawls and made the changes listed in
  `docs/reviews/2026-12-14-round2.md`. No person has reviewed any of it yet.
- **What Emma still has to verify** before relying on results:
  1. the registry (`registry/companies.yaml`): endpoints, statuses, and whether each route
     is one she is comfortable using (in particular the SmartRecruiters and `noindex`
     questions in `docs/legal_ethics.md`);
  2. the gold labels in `src/talent_atlas/resources/gold_titles.jsonl`, the AI-judged
     validation labels in `docs/reviews/validation_2026-12-12.csv` and the ontology in
     `resources/ontology.yaml`, with a domain expert;
  3. the statistical choices in `docs/methodology.md` (closure rule, repost thresholds,
     alert thresholds) and the literature references, which were written from memory;
  4. that the scheduled workflow runs cleanly on GitHub and the Pages site publishes;
  5. the legal review items, before sharing data beyond the repository;
  6. (the git history was rewritten on 2026-12-14/15 to remove the personal data of the
     first commit; asking GitHub Support to purge cached old commits is still open) and
     whether the per-description term sets in `data/features/` (which terms of a public
     4,000-term vocabulary a description contains) are something she is comfortable
     publishing. They replace nothing that was private, but they are new.

## Documentation map

| File | Contents |
|---|---|
| [`docs/methodology.md`](docs/methodology.md) | definitions, formulas, caveats, references |
| [`docs/coverage.md`](docs/coverage.md) | generated: N of 50 by route, latest crawl per company |
| [`docs/coverage_bias.md`](docs/coverage_bias.md) | generated: who is missing and what that could change |
| [`docs/reviews/`](docs/reviews/) | independent review reports and the judged validation samples |
| [`docs/data_dictionary.md`](docs/data_dictionary.md) | generated: every table and column |
| [`docs/data_card.md`](docs/data_card.md) | datasheet for the dataset |
| [`docs/data_contract.md`](docs/data_contract.md) | JSON files the front end reads |
| [`docs/operations.md`](docs/operations.md) | scheduled and local runs, budgets, growth |
| [`docs/legal_ethics.md`](docs/legal_ethics.md) | policy, observations, open questions |
| [`docs/roadmap.md`](docs/roadmap.md) | priorities and an honest commercial assessment |
| [`docs/build_report_2026-12-12.md`](docs/build_report_2026-12-12.md) | what was built and verified on day one, known gaps, next steps |
| [`docs/research/`](docs/research/) | background research notes (top-50 list, feasibility, landscape) |
| [`probe/`](probe/) | the original endpoint-reachability probe (feasibility tool) |

## Licence

Code: MIT ([`LICENSE`](LICENSE)). Derived data: CC BY 4.0, with the caveats in
[`DATA_LICENSE.md`](DATA_LICENSE.md). Job postings belong to their employers.
