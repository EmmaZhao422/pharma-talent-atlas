# Feasibility: can "crawl the top-50 pharma job posts" become a research-grade dataset?

**Short answer:** yes for 35 of the 50 companies today using only permitted routes, with one more partially reachable; no for 14 until their access changes or someone grants it. The crawling is the easy tenth of the work. The value, if any, comes from months of uninterrupted daily history plus a validated science-level tagging layer, and the commercial case is weak unless that layer proves something the generic vendors cannot show.

All access figures are from one honest-client probe run on Saturday 2026-12-12, about 09:20–09:45 UTC (`probe/results1.json`, `results_retest.json`, `results_corrected_hosts.json`). They describe that hour, not a permanent state.

## 1. Coverage found

| Outcome | Count | Companies |
|---|---|---|
| Verified, vendor posting API answered with data | 7 | Workday CXS: Eli Lilly (769 jobs), Takeda (1,692), Vertex (242). SmartRecruiters: AbbVie (2,118). Eightfold: Teva (540), BMS (688). Greenhouse: Kyowa Kirin North America (20). |
| Verified, careers-site sitemap → job page with schema.org JobPosting JSON-LD | 17 | Merck & Co., J&J, AstraZeneca, Roche, Novartis, Sanofi, GSK, Amgen, Bayer, CSL, Merck KGaA, UCB, Organon, Abbott, Eisai (US), Incyte, Jazz |
| Verified, SuccessFactors sitemap → HTML job page (microdata, no JSON-LD) | 11 | Novo Nordisk, Boehringer Ingelheim, Astellas, Daiichi Sankyo, Bausch Health, Grifols, Servier, Sun Pharma, STADA, Perrigo, Chiesi |
| **Total verified** | **35 of 50** | |
| Partial | 1 | Regeneron: listing page and job pages answer, but enumeration and structured data are unproven |
| Not reachable: Workday is the only route and it did not return data | 7 | Pfizer, Gilead, Viatris, Otsuka, Biogen, Menarini, Ipsen |
| Not reachable: site refused the honest client (403) | 1 | Dr. Reddy's |
| Not reachable: no job-level route identified | 6 | Sandoz, Chugai, Lundbeck, Sino Biopharmaceutical, Jiangsu Hengrui, Shanghai Pharmaceuticals |

By applicant-tracking system of record: Workday 23 companies (15 reachable, 12 of them only through the public careers front end), SAP SuccessFactors 11 (all reachable), SmartRecruiters 1, Eightfold 1, iCIMS 1, Greenhouse/iCIMS 1, not identified 12 (5 of those reachable through a Phenom or Radancy front end).

The verified routes expose roughly 44,000 job URLs or API totals, but that number is inflated: J&J's sitemap alone lists 20,880 job URLs across locales, and Bayer's count is two locale copies of 433 jobs. Excluding J&J the figure is about 23,000. A deduplicated count needs the first full crawl.

## 2. What the probes taught that changes the plan

1. **Workday behaviour is not one thing.** In one hour the same kind of request returned: JSON (Vertex wd501, Lilly wd115, Takeda wd502), HTTP 429 "Security Check: enable JavaScript and cookies" (most wd1/wd3/wd5/wd103 tenants), a "Workday is currently unavailable" maintenance page (several wd3/wd5 hosts; it was Saturday), and for BMS a maintenance page followed by a normal answer (total 694) fifteen minutes later. Nineteen Workday tenants never returned data. Whether that is weekend maintenance, IP reputation of a cloud host, or policy is not known. Retest on a weekday before concluding anything, and still never work around the check.
2. **Tenant hosts go stale.** The brief's example `lilly.wd5.myworkdayjobs.com` now answers HTTP 422; Lilly's own job pages link to `lilly.wd115`, which answered normally. Takeda likewise moved from wd3 to wd502. The registry must rediscover host, tenant and site from the company's own career pages on a schedule, not hard-code them.
3. **The careers front end is the dependable route.** Most large companies put a Phenom, Radancy, Paradox, Attrax or custom site in front of Workday, list its sitemaps in robots.txt, and embed JobPosting JSON-LD for search engines. That is a route they publish on purpose. It reached 28 companies; the vendor APIs reached 7.
4. **Sitemap dates are weak.** Every SuccessFactors sitemap sampled carried the same `lastmod` (2026-12-05) on every entry, so it cannot detect change. Change detection has to be by content hash of the job page.
5. **Workday list rows carry no absolute date** (Vertex's rows had title, path, location, requisition id only; the detail call has `startDate`). First-seen time must be the crawler's own observation.
6. **Personal data arrives uninvited** (recruiter and hiring-manager names in AbbVie's API, an HR contact name in a Boehringer description). Scrubbing at ingest is a requirement, not polish.
7. **robots.txt differs per path** (BI's RSS feed is disallowed, an iCIMS host disallows everything, Incyte asks for a 5-second delay). The crawler needs a real robots evaluator.

## 3. Risks, in order of how likely they are to sink the project

| Risk | Why it is real | Mitigation |
|---|---|---|
| The dataset has no history on day one and competitors have a decade | Lightcast, LinkUp and others hold years of postings; a longitudinal product needs months before its first credible trend. Postings that close before the first crawl are gone. | Start the daily crawl now and never miss a day; treat months 1–3 as method development. Test whether licensed history for 50 companies (LinkUp or Lightcast academic access) is affordable to backfill and to benchmark coverage. |
| Coverage is biased, not random | The 14 missing companies include Pfizer and Gilead, all three Chinese firms and most Japan-based hiring. Results will describe US/EU big pharma with Workday front ends or SuccessFactors. | Report coverage in every output. Ask the missing companies for permission or a feed. Do not write "top 50". |
| Access can be withdrawn at any time | Gating varied within an hour; one vendor policy change can remove a dozen companies. | Two routes per company where possible (API plus sitemap); gate detection that stops and alerts; weekly registry re-verification; keep raw responses so nothing collected is lost. |
| Postings are a noisy proxy for hiring | Evergreen and pipeline requisitions, one posting for many hires, reposts, internal-only fills, hiring freezes with postings left up, seasonal intern waves. | Model posting spells (first-seen, last-seen, repost links by requisition id); flag evergreen patterns; validate against reported headcount in annual reports and against known events (site openings, layoffs). |
| Tagging is wrong in ways that look like findings | "ADC", "ASO", "MS", "SAP", "AI" boilerplate; modality named in company description rather than the role. | The validation protocol in `p2_ontology_seed.md` section 6, section-aware matching, and versioned ontology. |
| Entity and scope noise | Abbott, Bayer, Merck KGaA, J&J post many non-pharma jobs; Grifols and CSL are dominated by plasma-centre staff; subsidiaries (Egis under Servier, Taro under Sun) share sites; multi-locale duplicates. | Function and segment filters; a company-entity table; dedupe on requisition id, not URL. |
| Legal exposure when it becomes a product | Contract terms unread for all 50; full-text redistribution; EU database right; GDPR. | See `p2_legal_ethics.md`; sell derived data, not text; legal review before any sale. |
| Commercial case | Generic job data sells for a few dollars per thousand postings; free multi-ATS datasets exist on GitHub; GlobalData already feeds pharma trade press with job analytics. | Decide early whether this is a research dataset (paper, thesis chapter, open panel) or a product. As a product it needs a buyer who pays for the science-level signal (competitive intelligence, business development, recruiters, site-selection teams). That demand is untested: interview ten such people before building beyond the crawler. |
| Operations | Silent failure is the classic way longitudinal crawls die: a selector breaks and a month is lost. | Per-company daily count monitors with alerts on zero or ±30% moves; canary job per route; a weekly human look at the dashboard. |

## 4. Recommended architecture

```
registry (p2_ats_registry.yaml, versioned)
   └─ weekly re-verification job: re-read career page → rediscover Workday host/tenant/site, robots.txt, sitemaps; mark open/gated
scheduler (daily, off-peak per region; per-host token bucket ≥2 s; robots cache; kill switch per company)
   └─ route adapters (one small module each, shared politeness client and honest User-Agent)
        workday_cxs · smartrecruiters · greenhouse · lever · eightfold_apply_v2 · eightfold_pcsx
        sitemap_jsonld (Phenom, Radancy, Paradox, Attrax, custom) · sitemap_rmk_html (SuccessFactors)
        every adapter: list → diff against known ids → fetch only new or changed details
        gate detector: 429 / challenge page / maintenance page → record, stop that host for the day, alert
raw store (append-only, compressed, content-addressed; request URL, time, status, headers; personal-data fields stripped before write)
parser → canonical posting record aligned to schema.org JobPosting
        (company, requisition id, title, locations, description text, datePosted as stated, employmentType, pay, employer facets/grades, source route, content hash)
history model → one row per posting version: first_seen, last_seen, version hash; a posting "closes" after N consecutive missed crawls (N tuned per route); reposts linked by requisition id
enrichment → section splitter → ontology tagger (regex baseline, then validated classifier) → site and entity resolution
marts → weekly panel: company × function × modality × technique × site × level; posting-duration tables
QA → coverage report per company per day, count-delta monitors, canary checks, ontology precision dashboard
```

Tooling for a first version: Python, the existing polite client in `probe/common.py`, SQLite or DuckDB with Parquet files, one scheduled runner on a fixed IP. Two cautions: hosted CI runners share cloud address ranges that are the most likely to be gated, so test before relying on them; and keep the raw store from the first day, because parsers will be rewritten and history cannot be re-fetched.

Load is small: after the first pass, daily work is about fifty list or sitemap reads plus detail fetches for new postings, in the low thousands of requests per day in total. The first pass of the largest site (J&J, about 21,000 URLs before locale filtering) takes roughly 12 hours at one request per two seconds; filter to one locale first.

## 5. Suggested first 12 weeks

1. **Week 1:** weekday re-probe of all 50 with the same client; fix the registry; build the seven API adapters and the two sitemap adapters; start daily crawling of the 35.
2. **Weeks 2–3:** history model, personal-data scrubber, monitors. Write to the 15 unreachable companies' talent-acquisition or web teams asking for a feed or permission (the honest User-Agent URL should explain the project).
3. **Weeks 3–6:** label 300 postings; validate and revise the ontology; publish precision and recall.
4. **Weeks 6–12:** first descriptive results (modality mix by company, posting durations by function, site-level maps) with coverage caveats; decide research versus product on the evidence of user interviews, not on the mentor's intuition alone.

## 6. Open items that were not resolved in this session

- The terms of service of every site and vendor: not read.
- Weekday behaviour of the 19 Workday tenants that never returned data.
- Sandoz, Lundbeck and Regeneron need a manual look at what their job-search pages call; Chugai, Sino Biopharmaceutical, Hengrui and Shanghai Pharmaceuticals need someone who reads Japanese/Chinese hiring portals.
- Whether Radancy sitemaps are capped (AstraZeneca showed exactly 500 job URLs) and whether Phenom child sitemaps beyond the three fetched per site add more.
- Structured-data check on SuccessFactors job pages beyond Novo Nordisk (only HTTP 200 was confirmed for the other ten).
- Tickers and the revenue table in `p2_top50.md` need a human spot-check.
