# Legal and ethical stance

**This is not legal advice.** It is the operating policy the code enforces, with the
reasoning behind it. The longer research note it is based on is
`docs/research/p2_legal_ethics.md`. Before the data is sold, shared in bulk, or the crawl is
scaled up, have a lawyer who works on data/IT law (US and EU) review it. If the project runs
under Duke, ask the IRB / data-protection contact whether it needs review.

## The rules the crawler enforces

| Rule | Where it is enforced |
|---|---|
| Public pages and public posting APIs only. No login, no account creation, no "apply" or talent-community endpoints. | adapters only call list/detail/sitemap/job-page URLs |
| One honest identity: `PharmaTalentAtlasBot/0.1 (+https://github.com/EmmaZhao422/pharma-talent-atlas; ...)`. No browser impersonation. | `http.DEFAULT_USER_AGENT` |
| robots.txt is fetched per host and every URL is checked (RFC 9309: longest match, wildcards, `Allow` beats `Disallow` on ties). `Crawl-delay` is honoured. | `robots.py`, `http.PoliteClient` |
| At most one request every 2 seconds per host (6 s for Workday), bounded retries with backoff, `Retry-After` honoured, a hard request budget per company per run, a circuit breaker. | `http.ClientConfig`, `crawl.CrawlSettings` |
| **A block is a stop sign.** HTTP 403, repeated 429, a bot-challenge page, or robots.txt answering 403/429 mark the crawl `gated`. The crawler backs off and records it. | `http.Blocked`, `crawl.py` |
| No recruiter or hiring-manager data. Structured fields that carry names are never read; e-mail addresses, phone numbers and "contact: Name" patterns are scrubbed from description text before anything is written. | adapters, `textutil.scrub_pii` |
| Description text is not republished. The dashboard and downloads carry derived fields and a link to the original posting. | `site/build.py`; `.gitignore` |
| Takedown: a company can be switched off with `enabled: false` in `registry/companies.yaml`. | `registry.py` |

### What is deliberately not in this repository

There is no proxy support, no IP rotation, no headless-browser fetching, no cookie or
JavaScript-challenge handling and no option to ignore robots.txt. These are not missing
features. When a site says no to an automated client, the correct response for this project
is to stop, use a route the site does offer to crawlers, or ask the company. Please do not
add them, and do not treat "run it from a different network" as a fix for a gated route:
`atlas crawl` behaves identically wherever it runs and the same stop-on-challenge rule
applies.

## What was observed on 2026-12-12

- **Workday.** Most tenants answered the documented CXS request with an HTTP 429 "Security
  Check" page (from GitHub-hosted runners and from the build sandbox alike). Three tenants
  answered single requests on the research probe (Vertex, Lilly, Takeda), but our own
  crawler was throttled on Vertex after about ten requests, at 2.5 s and again at 6 s
  spacing, before a 13-page enumeration could finish. Vertex is therefore marked `gated`
  (its partial snapshot of 220 postings is kept and labelled partial), Lilly and Takeda's
  Workday routes are `untested` and unused (both companies are read from their career
  sites instead). No Workday route is crawled at present. Workday's own `siteMap.xml` lists only 100
  postings and the HTML job pages answer with the same challenge, so they are not used.
- **SmartRecruiters (AbbVie).** The public Posting API answers, but
  `api.smartrecruiters.com/robots.txt` is `User-agent: * / Disallow: /` (only LinkedInBot is
  allowed). The API route is therefore marked `disallowed` and AbbVie is read from
  `careers.abbvie.com` (sitemap + JSON-LD), whose robots.txt allows it. **Decision for
  Emma:** SmartRecruiters documents this API as public; if their terms or a written answer
  from them permit research use, the route can be re-enabled by changing its status.
- **SuccessFactors.** The RSS feed under `/services/` is disallowed by robots.txt and is
  not used; sitemap and `/job/` pages are.
- **Eightfold (Teva, BMS).** robots.txt says `Disallow: /` followed by explicit
  `Allow: /api/apply` and `Allow: /api/pcsx`: the job API is permitted, everything else is not.
- Some job pages carry `<meta name="robots" content="noindex">` (Novo Nordisk). That is an
  indexing directive for search engines, not a crawl prohibition, and the pages are listed
  in the site's own sitemap. We do not republish their text. **Open question for review.**

## Description text {#description-text}

Job-description prose may be protected by copyright, and it can contain personal data that
a regex scrubber will not always catch (a recruiter's name in a free-text sentence). For
both reasons `data/descriptions/` is listed in `.gitignore`: the text is used for analysis
on the machine that crawls and is **not committed to the public repository by default**.

What is committed instead is `data/features/`: per-description derived facts (ontology
hits, degree and experience requirements, pay range, text length). The whole pipeline after
extraction runs from those, and an end-to-end test proves it.

Consequences to be aware of:

- In GitHub Actions the text is kept between runs with `actions/cache`, which is
  best-effort. If the cache is lost, existing features stay valid, but re-running an
  *improved* extractor on old postings needs the text again (it can be re-fetched only for
  postings that are still open).
- To keep the text durably, use a private store (a private repository or bucket) and point
  `--data-dir` at it, or remove the ignore line after legal review.

## Personal data

The project has no use for personal data and tries not to hold any. If you find a name,
e-mail address or phone number in any committed file, treat it as a bug: remove it, extend
`scrub_pii`, and add a test. Never build person-level tables and never join this data to
LinkedIn or similar sources.

## Terms of service

No site's terms of use were read for the first version. That is an open task; record the
outcome per company in the registry `notes`.

## Contact / takedown

Open an issue at https://github.com/EmmaZhao422/pharma-talent-atlas/issues or contact the
repository owner through her GitHub profile. A request from a company to be excluded is
honoured by setting `enabled: false` for it and deleting its snapshots on request.
