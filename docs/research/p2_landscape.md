# Landscape: who already sells job-posting data, what academics have done with it, and what open-source exists

Status key: **[opened]** = page or API was fetched this session (2026-12-12) from the sandbox shell with the project's honest User-Agent; **[search]** = URL surfaced by a web search, page not opened; **[memory]** = general knowledge, not re-checked this session, treat as UNVERIFIED.

## 1. Commercial and public providers

| Provider | What it is | Price evidence | Status |
|---|---|---|---|
| Lightcast (formerly Emsi + Burning Glass Technologies) | The reference commercial corpus of online postings with a skills taxonomy; the "Burning Glass" data behind most of the papers in section 3. https://lightcast.io/ | No price on the home page; sold by quote. | home page **[opened]**, no price found; history **[memory]** |
| LinkUp | Postings indexed directly from employer career sites (not job boards); sold to investors and researchers. https://www.linkup.com/ | Not readable: the site answered HTTP 403 ("Just a moment…" bot check) to the honest client. | **[opened → 403]**; description **[memory]** |
| Revelio Labs | Workforce intelligence built from professional profiles plus postings. https://www.reveliolabs.com/ | No price on the home page. | home page **[opened]**, no price found |
| Coresignal | Scraped public-web datasets and APIs (companies, employees, jobs). https://coresignal.com/pricing/ | Pricing page shows self-serve tiers: Mini $49/month, Starter $199/month, Pro $499/month, Growth $1,000/month ($0.007 per credit, 150,000 monthly credits), plus a free tier / 7-day trial. Which products each tier covers was not parsed; datasets appear to be quote-based. | **[opened]** |
| TheirStack | Job-posting and technographic API aimed at sales teams. https://theirstack.com/en/pricing | Credit plans: 1,500 credits $19/month ($12.67 per 1,000 jobs); 5,000 credits $45/month ($9.00 per 1,000); 10,000 credits $69/month ($6.90 per 1,000). | **[opened]** |
| JobsPikr (PromptCloud) | Job-data feeds. https://www.jobspikr.com/jobspikr-data-pricing/ | Page is a quote form with budget brackets starting at "less than $70 per month"; no list price shown. | **[opened]** |
| Thinknum | Alternative-data platform that includes job listings. https://www.thinknum.com/ | No price on the home page. | home page **[opened]**, no price found |
| Indeed Hiring Lab | Free aggregate indices (postings trackers by country/sector), not posting-level data. https://www.hiringlab.org/data/ | Free. The data portal redirected to an Indeed "Security Check" (HTTP 403) for the honest client, so the licence terms were not read. | **[opened → 403]**; CC-BY GitHub trackers **[memory]** |
| GlobalData "job analytics" | Trade press in the sector (Pharmaceutical Technology) runs stories off GlobalData's job-posting database, e.g. https://www.pharmaceutical-technology.com/news/jobs-signal-generative-ai-postings-skyrocket | Not checked. | **[search]** |
| Sector newsletters | "The Pharma Pay Report" (https://buttondown.com/pharmapaywatch/archive/pharma-biotech-job-trends-plus-new-aiml-report) and an IntuitionLabs article on AI skills in pharma postings (https://intuitionlabs.ai/articles/ai-skills-pharma-job-postings) show that someone is already publishing pharma hiring trend content. | n/a | **[search]** |

Read this table as: the generic market is crowded and cheap at the low end (single-digit dollars per thousand postings), and the high end (Lightcast, LinkUp, Revelio) sells history that a new crawler cannot recreate. A startup that merely resells "pharma job postings" competes on price with TheirStack/Coresignal and on history with Lightcast/LinkUp, and loses both.

## 2. What a pharma-only longitudinal set could offer that the generic ones do not

Each point is tied to something actually observed in the probes.

1. **Science-level tagging.** Generic taxonomies stop at "biology" or "clinical research". A domain ontology (modality, technique, therapeutic area, development stage; see `p2_ontology_seed.md`) lets you ask "how many open roles mention radioligand manufacturing, by company and site, per week". That is the core differentiator and it is a research problem, not a crawling problem.
2. **Employer-internal fields that boards drop.** AbbVie's SmartRecruiters feed exposes its internal job family, parent function, posting grade and salary band (`fixtures/p2/smartrecruiters_list_abbvie.json`). Workday facets expose the company's own job-category counts (Vertex: Commercial 47, Research 20, Quality 19 on 2026-12-12). Radancy job pages carry `baseSalary` in JSON-LD. Aggregators normalise these away.
3. **Daily first-seen/last-seen from the source of record,** keyed by the employer's requisition id (R-101060, REQ-30600, JR10003728…), plus full-text version history. That supports survival analysis of posting duration and detection of edits and reposts.
4. **R&D-site resolution.** Postings name the site (Ingelheim, Ridgefield, Gif-sur-Yvette, Lebanon IN). Mapping to a curated list of R&D and manufacturing sites is tractable for 50 companies and impossible at 5 million.
5. **Linkage to pipeline events.** The lead's probes already reach ClinicalTrials.gov, openFDA, SEC and FDA feeds. Hiring for a modality ahead of trial starts, plant approvals or deals is the kind of firm-strategy signal the literature below studies with far coarser labels.
6. **Honest provenance.** A per-company record of route, robots.txt and gate status (the registry) is itself unusual; vendors rarely disclose coverage gaps.

What it cannot offer: history before the first crawl day, and coverage of companies whose only route is gated (14 of 50 today; see `p2_feasibility.md`).

## 3. Academic literature that uses postings as data

All DOIs below were resolved against the Crossref API this session **[opened]**; titles and authors are as Crossref returned them.

| Paper | Why it matters here | Link |
|---|---|---|
| Deming & Kahn (2018), "Skill Requirements across Firms and Labor Markets: Evidence from Job Postings for Professionals", *Journal of Labor Economics* | Template for turning posting text into skill indicators and relating them to firm outcomes. | https://doi.org/10.1086/694106 |
| Hershbein & Kahn (2018), "Do Recessions Accelerate Routine-Biased Technological Change? Evidence from Vacancy Postings", *American Economic Review* | Within-firm changes in stated requirements over time; the upskilling design. | https://doi.org/10.1257/aer.20161570 |
| Acemoglu, Autor, Hazell & Restrepo (2022), "Artificial Intelligence and Jobs: Evidence from Online Vacancies", *Journal of Labor Economics* | Establishment-level AI exposure from vacancy text; closest analogue to "modality adoption". | https://doi.org/10.1086/718327 |
| Goldfarb, Taska & Teodoridis (2023), "Could machine learning be a general purpose technology? A comparison of emerging technologies using data from online job postings", *Research Policy* | Compares diffusion of technologies across industries through postings; directly reusable for ML-in-pharma. | https://doi.org/10.1016/j.respol.2022.104653 |
| Deming & Noray (2020), "Earnings Dynamics, Changing Job Skills, and STEM Careers", *Quarterly Journal of Economics* | Measures the rate of skill change in STEM jobs from posting text over time. | https://doi.org/10.1093/qje/qjaa021 |
| Atalay, Phongthiengtham, Sotelo & Tannenbaum (2020), "The Evolution of Work in the United States", *AEJ: Applied Economics* | Text-as-data methods on job ads (newspaper ads), with careful validation. | https://doi.org/10.1257/app.20190070 |
| Babina, Fedyk, He & Hodson (2024), "Artificial intelligence, firm growth, and product innovation", *Journal of Financial Economics* | Firm-level technology investment measured from hiring, linked to product innovation. | https://doi.org/10.1016/j.jfineco.2023.103745 |
| Modestino, Shoag & Ballance (2020), "Upskilling: Do Employers Demand Greater Skill When Workers Are Plentiful?", *Review of Economics and Statistics* | Requirement inflation; a caution that posting text moves with labour-market slack, not only strategy. | https://doi.org/10.1162/rest_a_00835 |
| Azar, Marinescu, Steinbaum & Taska (2020), "Concentration in US labor markets: Evidence from online vacancy data", *Labour Economics* | Employer concentration from vacancies; relevant to niche scientific labour markets. | https://doi.org/10.1016/j.labeco.2020.101886 |
| Alekseeva, Azar, Giné, Samila & Taska (2021), "The demand for AI skills in the labor market", *Labour Economics* | AI-skill demand and wage premia from postings. | https://doi.org/10.1016/j.labeco.2021.102002 |
| Kalyani, Bloom, Carvalho, Hassan, Lerner et al. (2021), "The Diffusion of New Technologies", NBER WP 28999 | Tracks technology diffusion across firms and regions via postings; the design closest to tracking ADCs, radioligands or in vivo CAR-T. | https://doi.org/10.3386/w28999 |
| Hansen, Lambert, Bloom, Davis, Sadun et al. (2023), "Remote Work across Jobs, Companies, and Space", NBER WP 31007 | State-of-the-art text classification of postings with a language model and a labelled validation set. | https://doi.org/10.3386/w31007 |

**Biopharma-specific:** no peer-reviewed study built on pharma job postings was verified this session; the one search run returned only trade and newsletter pieces (section 1). Treat "there is a gap" as a hypothesis to confirm with a proper literature search (Scopus/Google Scholar: "job postings" AND (pharmaceutical OR biotechnology)), not as a finding.

**Known measurement problems to cite and design around** **[memory]**: online vacancies over-represent professional and large-employer jobs; one posting can stand for several hires or none; postings are deduplicated and classified differently by each vendor; stated requirements move with the business cycle. Carnevale, Jayasundera & Repnikov (2014), *Understanding Online Job Ads Data* (Georgetown CEW) is the usual reference; link not re-verified.

## 4. Open-source scrapers for these ATSs

Star counts and last-push dates are from the GitHub search API on 2026-12-12 **[opened]**. Repository code was not audited; the "learn" column says what to look for, not what was confirmed.

| Repository | Stars | Licence | Last push | What to learn |
|---|---|---|---|---|
| https://github.com/speedyapply/JobSpy | 5,021 | MIT | 2026-11-20 | Job-board (LinkedIn/Indeed/Glassdoor) scraping library. Useful as a cautionary contrast: those boards forbid scraping in their terms and are not a route this project should use. |
| https://github.com/kalil0321/ats-scrapers | 229 | MIT | 2026-12-11 | Multi-ATS scrapers plus an open dataset; check its per-ATS adapters and company-to-tenant mapping against this registry. |
| https://github.com/rishilahoti/ashby-job-scraper | 77 | not stated | 2026-12-11 | Claims 850K+ jobs from 23,000+ companies pulled daily from career pages; study how it schedules and deduplicates. |
| https://github.com/anandanair/job-scraper | 51 | MIT | 2026-12-06 | Greenhouse/Lever/Ashby adapters. |
| https://github.com/adgramigna/job-board-scraper | 48 | MIT | 2025-11-27 | Greenhouse, Lever, Ashby, Rippling; a clean example of a scheduled pipeline into a warehouse. |
| https://github.com/christopherlam888/workday-scraper | 17 | MIT | 2026-12-11 | Workday-specific; compare its request shape with `fixtures/p2/workday_list_SCHEMA_ONLY.json`. |
| https://github.com/veresk06/open-ats-feed | 10 | MIT | 2026-09-05 | "Reproducible measurement of how many company job boards you can reach through the public ATS APIs": the same coverage question as this registry. |
| https://github.com/moonie0201/hiring-closures | 0 | CC0-1.0 | 2026-11-11 | Daily posting-closure counts for 1,574 career boards on six ATSs: a longitudinal design to compare against. |
| https://github.com/omkarcloud/workday-scraper | 2 | MIT | 2026-11-17 | Claims 11,500+ Workday companies; check how it copes with the 429 "Security Check", and do not copy any evasion. |

The existence of free, daily, multi-ATS datasets (kalil0321, rishilahoti) is the strongest argument that raw crawling is not the moat.
