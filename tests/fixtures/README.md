# Test fixtures: real recorded payloads

Everything here is a REAL response from a public career site or public posting API,
recorded on 2026-12-12 with an honest, rate-limited client
(`scripts/fetch_fixture.py`, User-Agent `PharmaTalentAtlasBot/0.1 (+repo URL)`, robots.txt
checked, at least 2 s between requests to a host), or copied from the research agent's
captures of the same day (`RESEARCH_FIXTURES_README.md` lists those and how they were
trimmed/redacted). They exist only so the parsers can be tested offline.

| File | Source | Notes |
|---|---|---|
| `workday/vertex_list_p0.json` | POST `vrtx.wd501.myworkdayjobs.com/wday/cxs/vrtx/Vertex_Careers/jobs` | full first page (20 of 242), real facets |
| `workday/vertex_detail.json` | GET `.../Vertex_Careers/job/United-States---Field-Based/Trade-Account-Associate-Director_REQ-30528` | full detail payload |
| `workday/vertex_detail_dmpk_truncated.json` | research capture | description truncated to 400 chars by the research agent |
| `workday/vertex_robots.txt`, `workday/vertex_sitemap.xml` | same host | the sitemap lists only 100 of 242 postings |
| `workday/challenge_429_page.html` | GET of a Workday HTML job page | the HTTP 429 "Security Check" interstitial; used to test gate detection |
| `eightfold/teva_list.json`, `teva_detail.json` | `www.careers.teva/api/apply/v2/jobs` | `branding` blob (~150 KB) removed from the list payload |
| `eightfold/bms_pcsx_search.json`, `bms_pcsx_detail.json` | `jobs.bms.com/api/pcsx/...` | search: research capture (2 positions); detail: marketing blob removed |
| `greenhouse/kyowakirin_list.json` | research capture | 3 of 20 jobs, long strings truncated |
| `lever/enveda_list.json` | research capture | NOT a top-50 company; documents the Lever response shape only |
| `smartrecruiters/abbvie_list.json`, `abbvie_detail.json` | research capture (via browser) | person names redacted by the research agent. This API route is `disallowed` in the registry (robots.txt); the fixtures test the adapter only |
| `jsonld/abbvie_job.html` | `careers.abbvie.com/en/job/...-jid-25723` | full page |
| `jsonld/jnj_job_trimmed.html` | `www.careers.jnj.com/en/jobs/r-112060/...` | trimmed to `<title>` + the JSON-LD script (original 308 KB) |
| `phenom/emd_job.html`, `emd_sitemap_index.xml`, `emd_sitemap1_first40.xml` | `careers.emdgroup.com` | sitemap trimmed to 10 non-job + 30 job URLs; one hiring-manager name inside an embedded page-data blob replaced by `[REDACTED_PERSONAL_DATA]` |
| `successfactors/novonordisk_job.html`, `novonordisk_sitemap.xml` | `careers.novonordisk.com` | full; contact name, phone number and CSRF token redacted |
| `successfactors/sunpharma_job.html` | `careers.sunpharma.com/job/Senior-Manager-HRBP/61717944/` | full; tenant with label-based location fields |
| `robots/*.txt` | robots.txt of `www.careers.teva`, `careers.emdgroup.com`, `api.smartrecruiters.com` | used by the robots matcher tests |

Personal data and tokens: `scripts/audit_personal_data.py` scans this directory in CI and
fails on any e-mail address, phone number, contact-name phrase, person field or credential.
The first version relied on a single `grep` for "recruiter|hiring manager" and missed a
named contact person with a phone number inside the Novo Nordisk job description, two
anonymous-session CSRF tokens and a corporate switchboard number; the 2026-12-12 review
replaced those values with `[REDACTED_PERSONAL_DATA]` / `[REDACTED_PHONE]` / `REDACTED`.
Redaction markers are the only edits made to recorded payloads.

Synthetic inputs are never stored here. Where a test needs a behaviour no recorded payload
shows (Workday pagination beyond 2,000 results, a mutable ATS over several days), the test
builds a clearly named synthetic source inline.

If you represent one of these employers and want a file removed, open an issue.
