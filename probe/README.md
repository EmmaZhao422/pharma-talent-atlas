# Endpoint reachability probe (feasibility tool)

`probe.py` was the first thing run for this project (2026-12-12, on a GitHub-hosted
runner via `.github/workflows/probe.yml`): one request per endpoint to see which public
sources answer an honest client. Its finding shaped the design: 23 of 25 Workday tenants
answered the very first request with an HTTP 429 "Security Check" page, so the crawler
treats such answers as `gated` and reads those companies through their career-site sitemaps
instead (or not at all).

Since the 2026-12-12 review it stores only `out/summary.json` (status, size, content type):
the raw response samples it used to commit contained third-party personal data and were
removed. It runs on manual dispatch only.

It is kept for reference and for re-checking feasibility. It is not part of the pipeline;
the crawler's own robots-aware client is `talent_atlas.http.PoliteClient`. The probe also
checks endpoints for a sibling project (FDA, ClinicalTrials.gov, SEC, ...), which is why
they appear in the script.
