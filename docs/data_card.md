# Data card (datasheet for the Pharma Talent Atlas dataset)

After Gebru et al., "Datasheets for Datasets" (2021). Version: first crawl, 2026-12-12.
Numbers that change daily are in `docs/coverage.md` (generated) and on the dashboard.

## Motivation

- **Purpose.** To observe *when* pharma job postings open, change and close, and *what*
  they ask for (function, seniority, modality, techniques, therapeutic area, site), so that
  hiring can be studied as a leading indicator of R&D strategy.
- **Who created it.** Emma Zhao (Duke University undergraduate). The first version of the
  code, registry and documentation was written by Claude (an AI model made by Anthropic) at
  her direction on 2026-12-12. No funding.

## Composition

- **Instances.** (a) *Observations*: posting `k` of company `c` was present on crawl date
  `d` with content hash `h`. (b) *Postings*: one row per posting with first/last seen,
  closure, versions. (c) *Features*: derived tags per posting.
- **Population.** The 50 largest pharmaceutical companies by FY2025 pharma revenue (Drug
  Discovery & Development "Pharma 50", 2026 edition; `docs/research/p2_top50.md`).
- **Is it a sample?** Yes, and not a random one (`docs/coverage_bias.md` quantifies what
  the missing companies could change). On 2026-12-12, 34 of the 50 companies had
  a permitted route that completed a crawl; 16 did not (their only known route was gated,
  disallowed, or not found). Missing companies include Pfizer, Gilead, Regeneron, Biogen,
  Vertex, Viatris and all three China-based firms. Within covered companies some sitemaps are capped or
  locale-specific (see registry notes), and some career sites cover whole conglomerates
  (Abbott, Bayer, Merck KGaA, J&J MedTech, plasma-centre staff at CSL and Grifols).
- **Fields.** See `docs/data_dictionary.md`.
- **Labels.** Function, seniority and ontology tags are machine-generated. Measured on
  AI-judged samples of real postings (precision only, section 3.2 of the methodology):
  function 92%, seniority 97%, lowest degree 97%, modality 81% of tags, each on a held-out
  sample of 40 postings with wide intervals. Skill and therapeutic-area tags and all recall
  figures are unmeasured.
- **Missing data.** Descriptions are fetched under a daily budget, so new large companies
  take several days to backfill (`details_pending`). Posting dates are absent or only
  bounded on some routes (`posted_date_precision`). Locations are free text parsed
  heuristically.
- **Confidential or personal data.** None intended. Recruiter names, e-mail addresses and
  phone numbers are scrubbed at ingest (best effort, regex-based), and
  `scripts/audit_personal_data.py` fails CI if any committed or published file contains
  one. Description text is not part of the public dataset; each description is represented
  by derived facts, by the set of terms it shares with a 4,000-term public vocabulary and
  by a 64-byte similarity sketch. The 2026-12-12 review found and removed personal data in
  two places of the first commit (raw probe responses, one recorded career page); the git
  history was rewritten on 2026-12-14/15 to remove it as well (`docs/legal_ethics.md`).
- **Simulated data.** `atlas run-all --offline` produces a clearly labelled simulated
  timeline for demos and tests (`simulated: true`, company slugs `demo-*` and `fixture-*`).
  It is written to `demo/`, never to `data/`.

## Collection

- **Mechanism.** `atlas crawl`: polite HTTP client, robots.txt honoured, one request per
  2 s per host, honest User-Agent. Routes: vendor posting APIs that answer normally
  (Eightfold, Greenhouse; the Workday adapter exists but no tenant currently completes a crawl) and career-site sitemaps with schema.org JobPosting
  JSON-LD or microdata (Phenom, Radancy, Attrax, Paradox, SuccessFactors RMK, custom).
- **Time frame.** Daily from 2026-12-12. There is no history before that date: every
  posting open on the first day is left-truncated.
- **Who collects.** A scheduled GitHub Actions workflow, or anyone running `atlas crawl`.
- **Ethical review.** None yet. See `docs/legal_ethics.md` for open items.

## Preprocessing

HTML to text, PII scrub, location parsing, content hashing, boilerplate removal, rule and
model classification, ontology matching, requirement and pay parsing. Raw ATS payloads are
not stored (only a hash); the cleaned description text is kept locally but not published.

## Uses

- **Intended.** Research and teaching on labour demand in pharma: posting durations by
  function, modality demand over time, geographic hubs, skill profiles.
- **Not suitable for.** Counting hires or headcount; ranking employers; salary benchmarks
  (pay ranges exist only where disclosure laws require them); any statement about "the top
  50" as a whole; investment decisions without independent verification.
- **Risks.** Over-reading noisy tags; mistaking coverage changes (a route becoming gated)
  for hiring changes; treating a closure as a hire.

## Distribution and maintenance

- Code: MIT. Derived data (snapshots, features, tables): CC BY 4.0, see `DATA_LICENSE.md`.
  Job-description text remains the property of the employers and is not redistributed.
- Maintainer: Emma Zhao. Errata and takedown requests: GitHub issues.
- Versioning: the git history *is* the version history (one commit per crawl day).
