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
| robots.txt is fetched per host and every URL is checked, **including every redirect target** (redirects are followed one hop at a time by the client, never by the HTTP library). RFC 9309: groups for the same agent are merged, longest match, wildcards, `Allow` beats `Disallow` on ties; a sloppy `User-agent: bot` group can add restrictions but never grant access. | `robots.py`, `http.PoliteClient` |
| `Crawl-delay` / `Request-rate` are honoured in full. A host that asks for more than 60 s between requests is not crawled at all, rather than crawled faster than it asked. | `http.ClientConfig.max_crawl_delay_s` |
| At most one request every 2 seconds per host (6 s for Workday), bounded retries with backoff, `Retry-After` honoured, a hard request budget per company per run, a circuit breaker. | `http.ClientConfig`, `crawl.CrawlSettings` |
| **A block is a stop sign.** HTTP 403, repeated 429, a bot-challenge page under any status code (also when served as robots.txt, a sitemap or a job page), or robots.txt answering 403/429 mark the crawl `gated`. The crawler backs off and records it. A gated, failed or empty response is never stored as "zero postings" and can never close a posting. | `http.Blocked`, `http.looks_like_challenge`, `crawl.py` |
| One crawl per company per day. A code push never starts a crawl; a second run on the same day fetches only what the first one did not. 15 consecutive unreadable detail pages or 45 minutes per company end the detail phase. | `.github/workflows/crawl.yml`, `crawl.CrawlSettings` |
| No recruiter or hiring-manager data. Structured fields that carry names are never read; e-mail addresses, phone numbers and "contact: Name" patterns are scrubbed from description text before anything is written. Everything committed and everything published is scanned in CI, and a hit fails the build. | adapters, `textutil.scrub_pii`, `scripts/audit_personal_data.py` |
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

What the 2026-12-12 review found, so that nobody over-trusts the scrubber:

- **Committed files did contain personal data.** The reachability probe had committed raw
  third-party responses: a recruiter's name in a SmartRecruiters `creator` field, and
  study-contact e-mail addresses and phone numbers from ClinicalTrials.gov. One recorded
  career page in `tests/fixtures/` named a contact person with a phone number. They were
  removed from the current tree, but **they are still in the git history** (commits
  `32d3db2`, `0f42ff3`, `603465e`). Removing them from history needs a history rewrite and a
  force-push by the repository owner; until then the repository still publishes them.

  **Update, 2026-12-15 (written by an AI agent, Claude, at the owner's request).** The history
  was rewritten on 2026-12-14/15 at the owner's request to remove (a) a personal e-mail address
  of the owner from an early probe script's User-Agent string and from one commit's author
  field, (b) personal data of third parties in the pre-redaction versions of five recorded
  fixtures and in the raw probe responses, (c) page-embedded keys and tokens in those fixture
  versions, (d) description text (checked: none was ever committed outside the recorded test
  fixtures) and (e) all of `probe/out/` except `summary.json`; earlier commit hashes were
  remapped, and the hashes cited in this repository now name the rewritten commits. The old
  fixture versions were replaced, in every commit, by the redacted versions that are in the
  tree today; one phone number that had been copied from a fixture into a code comment in
  `src/talent_atlas/textutil.py` was replaced by `[redacted]` (the only change to the current
  tree). No snapshot or feature file was changed. Limits: GitHub can keep serving the old
  commits to anyone who has their full hash, and in caches, until it collects them (only
  GitHub Support can force that); Actions logs and artifacts were not touched; clones and
  forks made before the rewrite still hold the data. Still present and known: one
  anonymous-session CSRF token of a career page in `tests/fixtures/phenom/emd_job.html`
  (a `div`, not seen by the audit's patterns); it is not personal data and is left for the
  owner to decide.
- **The first scrubber was too narrow.** Its phone pattern matched North American numbers
  only and its name patterns English phrases only. On the 16,808 descriptions stored locally
  from the first crawl it had left 304 phone numbers and 54 names of contact persons in 378
  descriptions (2.2%). That text was never committed or published. The scrubber now covers
  international, trunk-prefix and label-led phone formats, obfuscated e-mail addresses,
  personal profile URLs, contact labels and verbs in several languages, and names standing
  next to a contact line; on the same text no pattern of the audit matches any more.
- **Still best effort.** A name in running prose ("Jane leads the team") is not recognised
  by any regex. That is the reason description text is neither committed nor shown.
- Because the scrubbed text changes, descriptions re-fetched after 2026-12-12 that used to
  contain a phone number or name get a new hash once; the lifecycle engine records that as
  one spurious `edit` version for those postings (about 2% of them).

`scripts/audit_personal_data.py` (e-mail addresses, phone numbers, person fields such as
`recruiter` / `hiringManager` / `creator`, contact-name phrases, employee ids, API keys and
tokens) runs in CI over `data/`, `registry/`, `tests/fixtures/`, `probe/out/`, `docs/` and
over the built site before it is published. Its report masks what it finds.

## Terms of service

**No site's terms of use have been read**, neither for the first version nor in the
2026-12-12 review. Nothing in this repository should be taken as a statement that any
site's terms permit this crawl. robots.txt compliance is not terms-of-use compliance. This
is an open task for a person: read the terms of each covered career site (and of the ATS
vendors behind them), record the outcome per company in the registry `notes`, and switch
off (`enabled: false`) any company whose terms forbid automated access.

## Contact / takedown

Open an issue at https://github.com/EmmaZhao422/pharma-talent-atlas/issues or contact the
repository owner through her GitHub profile. A request from a company to be excluded is
honoured by setting `enabled: false` for it and deleting its snapshots on request.
