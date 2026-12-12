# Pharma Talent Atlas: research report

Date: 2026-12-12. Times are US Eastern (ET).

**Who did what.** The topic came from a mentor's brief of 2026-11-29. Emma Zhao set the requirements: difficulty at the level a PhD student could reach, research across several directions first, feasibility backed by data, and a written report. The access policy below (permitted routes only, no description text published) was adopted by the AI during the build and still awaits her confirmation. The research, code, data and this report were produced by AI assistants (Claude) on 2026-12-12. No human has reviewed the code or the numbers yet.

**How to read the numbers.** `[re-checked]` means the AI that wrote this report re-opened the data tables, the registry, the live service or the run log on 2026-12-12 between about 10:00 and 10:25 ET. Everything else is as reported by the AI research and build passes.

## 1. Problem

The brief: build a crawler that collects the job postings of the top-50 pharma companies, starting with scientist roles; after a few months it becomes a valuable database, possibly the basis of a startup.

The research question behind it: hiring is one of the few R&D signals that is public and early. A daily record of when postings open, change and close, tagged at the level of modality and technique, could show which companies are building what, and where. A single scrape cannot; the value is in the time dimension.

## 2. Landscape

Prices were read from vendor pages by the research AI; products were not tested.

| Provider | What it sells | Public price found |
|---|---|---|
| Lightcast (https://lightcast.io/) | the reference commercial corpus of postings with a skills taxonomy | by quote |
| LinkUp (https://www.linkup.com/) | postings indexed from employer career sites | not readable (HTTP 403) |
| Revelio Labs, Thinknum | workforce and alternative data | none on the home page |
| Coresignal (https://coresignal.com/pricing/) | scraped public-web datasets and APIs | tiers from $49 to $1,000 per month |
| TheirStack (https://theirstack.com/en/pricing) | job-posting API | $19 to $69 per month, about $7 to $13 per 1,000 jobs |
| Indeed Hiring Lab | free aggregate indices, no posting-level data | free |

Free, daily, multi-ATS datasets also exist on GitHub (for example https://github.com/kalil0321/ats-scrapers). Raw crawling is therefore not a moat: the low end sells postings for a few dollars per thousand and the high end sells a decade of history.

What a pharma-only longitudinal set could add: science-level tags (modality, technique, therapeutic area) that generic taxonomies do not reach; first-seen and last-seen dates from the source of record; and an honest per-company record of what is and is not covered. It cannot offer history before the first crawl or coverage of gated employers.

Academic work uses postings as data at scale, for example Deming and Kahn (2018), Hershbein and Kahn (2018), Acemoglu et al. (2022), Kalyani et al. (2021) and Hansen et al. (2023). The research pass did not verify any peer-reviewed study built on pharma postings. That is one search, so treat the gap as a hypothesis.

## 3. Route feasibility

The company list is Drug Discovery & Development's Pharma 50 (2026 edition, FY2025 pharma revenue). The figures were extracted from the page by a tool and have not been checked by hand.

A probe on a GitHub-hosted runner at 04:23 ET sent one request to each of 25 guessed Workday tenant addresses: 23 answered HTTP 429 with a "Security Check" page `[re-checked]`. A second run at 09:55 ET got 24 `[re-checked]`. Some of the guessed hosts were stale, so the count overstates slightly, but the pattern is clear. The policy adopted: never work around a check; use the routes sites publish for machines (robots.txt-listed sitemaps and schema.org JobPosting markup); report coverage honestly.

Applicant-tracking system by company, tallied from the registry `[re-checked]`:

| System of record | Companies | Covered now | Route in use |
|---|---|---|---|
| Workday | 23 | 14 | the company's own career site (sitemap + JSON-LD); BMS through its career site's Eightfold job API |
| SAP SuccessFactors | 11 | 11 | sitemap + job pages with microdata |
| SmartRecruiters (AbbVie) | 1 | 1 | career site; the API host's robots.txt disallows everything `[re-checked]` |
| Eightfold (Teva) | 1 | 1 | public job API, explicitly allowed in robots.txt |
| iCIMS (Incyte) | 1 | 1 | the company's own career site, at its 5-second crawl delay |
| Greenhouse (Kyowa Kirin North America) | 1 | 1 | job-board API |
| Not identified | 12 | 5 | career-site sitemap + JSON-LD |
| **Total** | **50** | **34** | |

Why 16 companies have no permitted route (the list is `[re-checked]`; the reasons are AI-reported):

- **Nine are Workday tenants that gate.** Pfizer, Gilead, Viatris, Otsuka, Biogen, Menarini and Ipsen link straight from the corporate site to Workday, so there is no separate career site to read. Regeneron has one, but enumeration is unproven. Vertex answered single requests, but a 13-page enumeration was throttled with HTTP 429 after about ten requests, at 2.5-second and at 6-second spacing.
- **Seven have no job-level route identified.** Sandoz and Lundbeck load jobs client-side; Chugai, Sino Biopharmaceutical, Hengrui and Shanghai Pharmaceuticals hire mostly through other portals; Dr. Reddy's answered HTTP 403.

The research probe counted 35 verified companies. The build dropped Vertex after its own crawler was throttled, which gives 34.

**Legal and ethical boundary (not legal advice).** One honest User-Agent; at most one request per two seconds per host; robots.txt evaluated per URL under RFC 9309 (https://www.rfc-editor.org/rfc/rfc9309), including `Crawl-delay`; a 403, repeated 429 or challenge page marks the route `gated` and the crawler stops; recruiter and hiring-manager fields are never read and e-mail addresses, phone numbers and contact names are scrubbed before storage, because such names are personal data under the GDPR even when they are public; description text is not committed or shown. No site's terms of use have been read yet. The case-law summary in `docs/research/p2_legal_ethics.md` was written from memory.

## 4. Method choices and why

**Closure only after two complete crawls.** A posting missing today may be a failed page, a gated host or a real closure. Only complete crawls count as evidence of absence, so a pagination failure is not read as five hundred closures.

**Survival analysis with left truncation and right censoring.** Postings already open on the first crawl have unknown age; postings still open have unknown end. Ignoring this overstates durations, because short-lived postings that closed before the first crawl are never seen (a simulation in the test suite shows a naive median 1.5 times too large). Kaplan-Meier with delayed entry and log-rank tests are the standard tools.

**Repost detection.** A requisition closed and re-opened under a new id is not new demand. Near-identical descriptions are linked with shingles and MinHash.

**Distinctive terms with Fightin' Words.** Weighted log-odds with an informative Dirichlet prior (Monroe, Colaresi and Quinn 2008) shrinks both very common and very rare words, which raw frequency and plain log-odds do not.

**Shares, not counts, for shift alerts.** A hiring surge should not read as a modality shift. Alerts use an exact Poisson rate test with Benjamini-Hochberg control and are leads for a human, not findings.

**Rules first for function and seniority.** Ordered regular expressions on titles are auditable; a TF-IDF logistic model fills in only what the rules cannot place.

Formulas are covered by hand-computed unit tests. The references in `docs/methodology.md` were written from memory.

## 5. First results, with caveats

First real crawl, 2026-12-12, read back from the derived tables `[re-checked]`.

| Measure | Value |
|---|---|
| Companies with a complete crawl | 34 of 50 |
| Postings | 21,423 (plus a partial Vertex snapshot of 220, 21,643 tracked) |
| With description analysed | 18,929 |
| Non-English descriptions | 3,239 (17%) |
| With an explicit pay range | 5,868, of which 5,345 in USD |
| Mentioning a doctorate | 2,799 (15% of descriptions) |
| Tagged "research" | 1,395 |
| Function "other" | 2,330 |
| No parsed country | 22% |
| Closed postings | 0 |
| Left-truncated | 100%; 82% carry an exact posting date from the site |

Tag quality: function rules scored 70.4% on 125 real titles before tuning and 80.8% after; seniority 87.2% and 95.2%. The second pair is a development-set figure and the gold labels are AI-assigned. The "research" class rests on 8 gold titles `[re-checked]`. The ontology has no measured precision or recall, and it counts mentions, not requirements.

Known quirks inside covered companies: AstraZeneca's sitemap lists exactly 500 URLs and is probably capped; Abbott, Bayer, Merck KGaA and J&J include non-pharma businesses; CSL and Grifols are dominated by plasma-centre roles.

Tests: 194 pass locally and on GitHub Actions (Python 3.11 and 3.13) `[re-checked]`. The first crawl on GitHub Actions started at 09:54 ET and was cancelled at 10:09 ET before any shard finished, so it produced no data `[re-checked]`. The crawler has not yet completed a run on GitHub-hosted runners; whether the 34 career sites answer those runners is unknown. The first scheduled run is 00:17 ET on 2026-12-13.

## 6. Limitations

1. **One crawl day.** Durations, trends, closures, reposts and shift alerts are empty on real data. They are exercised only by tests and a simulated demo.
2. **Coverage is partial and not random.** Missing companies include Pfizer, Gilead, Regeneron, Biogen and Vertex, all three China-based firms and most Japan-based hiring. Nothing here describes "the top 50".
3. **Tags are machine-made and unvalidated.** Any chart built on them is provisional.
4. **Postings are not hires.** A closure is not a hire; evergreen requisitions never close.
5. **Access is at the sites' discretion** and can change any day.
6. **Personal data arrives uninvited.** Scrubbing is regex-based, and a name in free prose can survive. This is why description text stays out of the public repository.
7. **Process notes.** The first four crawls ran at one request per second before the two-second rule was adopted. During research, a cloud browser fetched one robots-disallowed RSS feed once, before that site's robots.txt had been read; nothing from it was stored.
8. **The commercial case is weak** until the tagging layer shows something generic vendors cannot.

## 7. Next steps

1. Crawl every day without a gap. A posting that opens and closes while the crawler is down is never seen. Durations need 8 to 12 weeks.
2. Relabel the 125 gold titles blind; label about 300 postings with two annotators and report agreement; replace the development-set scores.
3. Weekly route check; one polite weekday re-check of Workday, recorded whatever the outcome.
4. Read the terms of use of each career site and vendor API.
5. Pharma-only filter for conglomerate sites; section-aware tagging; non-English handling.
6. Ask the 16 uncovered companies for a feed or written permission.
7. Test one falsifiable claim, for example that a shift in modality mix precedes a class of public disclosures by a stated number of weeks. If it holds, the first product is a report or an academic partnership, not a subscription feed.

## References (links as given in the research notes)

- Ranking source: https://www.drugdiscoverytrends.com/pharma-50-2026-the-top-spot-in-pharma-rarely-lasts-lilly-is-betting-it-can-change-that/
- Deming and Kahn (2018): https://doi.org/10.1086/694106
- Hershbein and Kahn (2018): https://doi.org/10.1257/aer.20161570
- Acemoglu, Autor, Hazell and Restrepo (2022): https://doi.org/10.1086/718327
- Kalyani et al. (2021): https://doi.org/10.3386/w28999
- Hansen et al. (2023): https://doi.org/10.3386/w31007
- RFC 9309, Robots Exclusion Protocol: https://www.rfc-editor.org/rfc/rfc9309
- GDPR: https://eur-lex.europa.eu/eli/reg/2016/679/oj
