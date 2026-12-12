# Pharma Talent Atlas: build report (2026-12-12)

Repository: `/home/claude/n1212/p2/pharma-talent-atlas` (git, branch `main`, 7 commits, nothing
pushed). Written by Claude at the end of the first build session.

## 1. Three decisions that need Emma's (or the lead's) attention before pushing

1. **Description text is not committed.** The task brief asked for description shards under
   `data/descriptions/` in the repo. The research legal note says not to republish full
   job-description text without legal review, and a regex scrubber cannot guarantee that no
   recruiter name survives in free text. Publishing is irreversible, so I kept the layout
   and code exactly as specified but put `data/descriptions/` in `.gitignore`. What is
   committed instead is `data/features/` (derived facts per description, 0.9 MB), and an
   end-to-end test proves the pipeline runs from those alone. The 26 MB of text from
   today's crawl is on disk at `data/descriptions/` in the build tree, untracked. To
   publish it after review, delete one line in `.gitignore`. Cost of the default: in
   Actions the text survives between runs only through `actions/cache` (best effort).
2. **AbbVie is read from careers.abbvie.com, not the SmartRecruiters API.** The API answers
   (and the research registry recommended it), but `api.smartrecruiters.com/robots.txt` is
   `User-agent: * / Disallow: /`. I marked that route `disallowed` and used the career
   site's sitemap + JSON-LD (robots.txt allows it; 1,807 postings crawled). If
   SmartRecruiters' terms permit research use, flip the status in the registry.
3. **No Workday route is in use; coverage is 34 of 50, not 35.** Vertex's tenant answered
   single requests, but a full enumeration (13 pages) was throttled with HTTP 429 after
   about ten requests, at 2.5 s spacing and again at 6 s. I recorded Vertex as `gated`
   (its partial snapshot of 220 postings is kept, labelled partial), set Lilly's and
   Takeda's Workday routes to `untested` (both are crawled through their career sites), and
   did not try anything else.

## 2. What works

Everything below was run in this session.

- **Crawl** (`atlas crawl`): polite client (robots.txt per URL with an RFC 9309 matcher,
  one request per 2 s per host, 6 s for Workday, `Crawl-delay` honoured, backoff with
  `Retry-After`, request budget, circuit breaker), gate detection (403 / repeated 429 /
  HTML challenge where JSON was expected / robots.txt answering 403 or 429), per-company
  crawl-health files. No proxy, UA-spoofing, headless-browser or challenge-handling code
  exists.
- **Adapters** behind one interface: `workday`, `greenhouse`, `lever`, `smartrecruiters`,
  `eightfold` (apply/v2 and pcsx), `jsonld` (generic sitemap + schema.org JobPosting),
  `phenom`, `successfactors` (microdata + page labels), `icims`.
- **First real crawl, 2026-12-12**: 34 companies complete, 1 partial. 21,643 postings,
  18,929 with description fetched and analysed. Committed in
  `data/snapshots/2026-12-12/` (3.2 MB) and `data/features/` (0.9 MB).
- **Lifecycle engine**: first/last seen, closure only after N=2 consecutive *complete*
  crawls, spells, versions (edit vs. description backfill), left truncation, right
  censoring, route-change censoring, date bumps, repost links (shingles + MinHash LSH),
  multi-location duplicate groups. 19 edge-case tests.
- **Extraction**: boilerplate removal, function/seniority rules + TF-IDF logistic model
  with company-grouped CV, ontology matcher (16 modalities, 46 skills, 14 therapeutic
  areas) with negation filter, degree/years parser, pay-range parser, Fightin' Words,
  NMF topics, English-language flag.
- **Analytics**: weekly velocity, stock/flow, Kaplan-Meier with left truncation + log-rank
  + a small Cox fitter, HHI, demand index, exact Poisson shift tests with BH control,
  TF-IDF cosine similarity. All tested against hand-computed values.
- **Outputs**: Parquet tables + `atlas.duckdb`, generated data dictionary (22 tables,
  checked against the built tables by a test), static dashboard (8 pages, vanilla JS, no
  CDN) with CSV/Parquet downloads, JSON contract in `docs/data_contract.md`.
- **Offline demo**: `atlas run-all --offline` builds a 28-day SIMULATED timeline (banner,
  `simulated: true`, written to `demo/`, refuses to overwrite real data) in about 5 s.
- **Timings on the real data**: full pipeline from scratch 7 min 40 s; incremental re-run
  1 min 47 s.
- **Checked visually**: dashboard pages rendered in headless Chrome for the demo and the
  real build, no console errors. With one crawl day the duration, flow and alert views are
  (correctly) empty.

## 3. Test summary

```
$ pytest
........................................................................ [ 37%]
........................................................................ [ 74%]
..................................................                       [100%]
194 passed in 11.25s

$ ruff check .
All checks passed!
```

| File | Tests | Covers |
|---|---|---|
| `test_adapters.py` | 35 | every adapter except iCIMS replayed on real recorded payloads; Workday pagination, facet slicing past the 2,000 cap, budget, challenge page (synthetic tenant for slicing only) |
| `test_http_robots.py` | 20 | real robots.txt files (Teva, EMD, SmartRecruiters, Vertex); rate limit, retries, 429/403/challenge, budget, breaker |
| `test_crawl_storage.py` | 13 | carry-forward, refresh, detail backlog, gated/failed/partial, drop guard, byte-deterministic files, content-addressed stores |
| `test_lifecycle.py` | 19 | missed crawl, partial crawl, gated days, closure rule, reopen, edit, backfill, truncation, censoring, route change, determinism |
| `test_reposts.py` | 8 | Jaccard by hand, MinHash, LSH, repost rules, lineages, duplicates |
| `test_extraction.py` | 46 | rules, gold set, model + grouped CV, ontology traps and negation, boilerplate, degrees/years, pay, Fightin' Words by hand |
| `test_analytics.py` | 18 | KM (with and without truncation) by hand, truncation-bias simulation, log-rank by hand, Cox, stock/flow identity, HHI, BH, exact Poisson test, similarity |
| `test_registry_site.py` | 7 | registry integrity, route selection, markdown renderer, strict JSON |
| `test_e2e_offline.py` | 8 | `run-all --offline` end to end, data contract, DuckDB vs. dictionary, determinism, run without description text |
| `test_textutil_geo.py` | 20 | HTML to text, PII scrub, location parsing, language heuristic |

`mypy src/talent_atlas`: 5 errors left, all `bs4` stub overloads; mypy is not in CI.

## 4. Coverage: verified vs. untested live

Full table with evidence: `docs/coverage.md` (generated) and `registry/companies.yaml`.

**Crawled live today by this code, status complete (34):**

| Route | Companies (postings / with description) |
|---|---|
| `jsonld` (11) | AbbVie 1,807/1,804; J&J 1,389/1,000; AstraZeneca 500/498; Novartis 1,165/1,000; Sanofi 1,118/1,000; Amgen 1,458/1,000; Takeda 988/988; Bayer 433/433; CSL 1,147/999; Incyte 78/78; Jazz 66/66 |
| `phenom` (9) | Lilly 769/740; Merck & Co. 310/281; Roche 1,229/995; GSK 800/797; Merck KGaA 904/904; UCB 354/354; Organon 110/104; Abbott 1,885/978; Eisai 56/55 |
| `successfactors` (11) | Novo Nordisk 482/481; Boehringer Ingelheim 891/890; Astellas 65/65; Daiichi Sankyo 309/309; Bausch Health 72/72; Grifols 885/885; Servier 286/286; Sun Pharma 276/276; STADA 138/138; Perrigo 91/91; Chiesi 124/124 |
| `eightfold` (2) | BMS 678/678 (API reported 688); Teva 540/540 |
| `greenhouse` (1) | Kyowa Kirin North America 20/20 |

Where "with description" is below the posting count, the run hit the 1,000-detail cap I set
for the first crawl (the backlog is fetched on following days) or individual pages had no
JobPosting markup.

**Partial / gated (1):** Vertex (Workday), 220 of 242 listed, no descriptions.

**No permitted route (16):** Pfizer, Gilead, Regeneron, Viatris, Vertex, Sandoz, Otsuka,
Biogen, Chugai, Menarini, Sino Biopharm, Hengrui, Ipsen, Dr. Reddy's, Lundbeck, Shanghai
Pharma. Evidence per company is in the registry.

**Adapters by how far they were verified:**

| Adapter | Real fixtures | Live crawl today |
|---|---|---|
| jsonld, phenom, successfactors, eightfold (v2 + pcsx), greenhouse | yes | yes, complete |
| workday | yes (Vertex list, detail, robots, challenge page) | list and detail calls work; a complete crawl was gated |
| smartrecruiters | yes (research captures, names redacted) | not run: robots.txt disallows the API |
| lever | yes (Enveda, not a top-50 company) | not run: no top-50 company uses it |
| icims | none | untested |

The Workday facet-slicing path (tenants above 2,000 postings) is tested only against a
synthetic tenant, since no reachable tenant is that large.

## 5. Known gaps and caveats

- **One crawl day.** Closures, durations, velocity, shift alerts and repost links are
  empty on the real data; they are exercised only by tests and the simulated demo.
- **Tags are lightly validated.** Function rules: 70.4% on 125 gold titles before tuning,
  80.8% after (seniority 87.2% then 95.2%). The "after" figures are development-set
  numbers and the gold labels were made by me, not a human. The text model agrees with the
  rules 77% of the time on unseen companies. The ontology has no measured precision/recall
  and counts mentions, not requirements (for example "Vaccines" is inflated by company
  blurbs that survive boilerplate removal).
- **2,330 postings are function "other"**, mostly the 2,714 without a description yet
  (their titles are still URL slugs) and non-English titles. 17% of descriptions are not
  English; they are flagged and excluded from term statistics but otherwise under-tagged.
- **Coverage quirks inside covered companies.** AstraZeneca's sitemap lists exactly 500
  URLs (probably capped). J&J's 1,389 are English-locale pages only. Abbott, Bayer, Merck
  KGaA and J&J include non-pharma businesses; CSL and Grifols are dominated by
  plasma-centre roles. For Merck & Co. the research probe counted 580 job URLs; the crawl
  found 310 distinct ids. 22% of postings have no parsed country (more than half of those
  are postings without a description yet).
- **Edits are detected late.** Descriptions are re-fetched every 14 days; on SuccessFactors
  sites nothing in the list view signals a change.
- **Repository growth.** About 150 bytes per posting per day: 3.2 MB per day at today's
  coverage, about 1.2 GB per year. Delta-encoded snapshots are on the roadmap, not built.
- **Workflows are untested on GitHub.** `ci.yml`, `crawl.yml` (6-shard matrix, commit
  back, gh-pages publish via `peaceiris/actions-gh-pages`) parse as YAML and mirror
  commands I ran locally, but have never executed. Expect a first-run fix or two.
- **PII scrubbing is regex-based.** Checked on today's stored text: all 46 "Recruiter:" /
  "Hiring Manager:" labels were replaced and no e-mail address remains; the committed
  snapshot and feature files contain none either. Names in free prose can still survive.
- **Things I did not do:** read any site's terms of use; dark-mode visual check; mypy in
  CI; a second annotator for anything.
- **Process notes.** The first four crawls (AbbVie, Merck KGaA, Novo Nordisk, Teva) ran at
  1 request/s before I adopted the 2 s rule; all later ones ran at 2 s. Total load was
  about 22,000 requests across 35 hosts, including re-runs of five SuccessFactors sites
  after a parser fix. One recorded fixture (`phenom/emd_job.html`)
  contained a hiring manager's name inside a page-data blob; I redacted it and rewrote the
  local history so it is in no commit. `/home/claude/pharma-talent-atlas` (the lead's
  clone with `probe/`) was not modified; `probe/` and `probe.yml` are copied into this
  tree.

## 6. Exact next steps

1. Decide the three items in section 1.
2. Merge this tree into the GitHub repo and push. In the repo settings set *Actions →
   Workflow permissions → Read and write* and *Pages → gh-pages / root*. The push triggers
   `ci` and `crawl`.
3. Watch the first scheduled `crawl` run: the 2026-12-13 snapshot should appear, the
   detail backlog (2,714 postings) should shrink, and the Pages site should publish. Fix
   whatever the first run on GitHub runners reveals; a gated company is recorded, not an
   error.
4. Keep it running daily. From the second day closures become pending; from the third
   they are confirmed. Durations become meaningful after 8 to 12 weeks.
5. Re-label `src/talent_atlas/resources/gold_titles.jsonl` blind, and label about 300
   postings for the ontology; replace the development-set numbers in
   `docs/methodology.md`.
6. Weekly: `make coverage`, read the crawl-health table, update route statuses. Re-check
   Workday once on a weekday with `atlas crawl --company vertex --recheck-gated`; record
   the outcome and leave it at that.
7. Then, in order: pharma-only filter for conglomerate sites, section-aware tagging,
   delta-encoded snapshots (see `docs/roadmap.md`).

## 7. Where things are

| Path | What |
|---|---|
| `README.md`, `CLAUDE.md` | overview, quickstart, rules for future sessions |
| `docs/methodology.md` | definitions, formulas, references (references written from memory: check before citing) |
| `docs/coverage.md`, `docs/data_dictionary.md` | generated |
| `docs/legal_ethics.md`, `docs/data_card.md`, `docs/operations.md`, `docs/roadmap.md`, `docs/data_contract.md` | policy, datasheet, running it, plans, front-end contract |
| `docs/research/` | copies of the research agent's notes (top 50, feasibility, landscape, ontology seed, legal) |
| `registry/companies.yaml` | 50 companies, routes, status, evidence (generated by `scripts/import_research_registry.py` from `registry/research/`) |
| `tests/fixtures/` | real recorded payloads, with a README on provenance and trimming |
| `site/dist/` | the real-data dashboard as built at the end of the session (not committed) |
