# Roadmap

Honest priorities, most valuable first. Background: `docs/research/p2_feasibility.md` and
`docs/research/p2_landscape.md`.

## 0. The one thing that cannot be recovered later

**Crawl every day without gaps.** A posting that opens and closes while the crawler is
down is never seen, and every analysis here depends on the time dimension. Before any new
feature: make the scheduled workflow run for 30 consecutive days and watch the
crawl-health table.

> **Status after the 2026-12-12 review** (`docs/reviews/2026-12-12-round1.md`). Done:
> delta-encoded snapshots; a first measured tag precision (AI-judged, two samples) and
> fixes for the systematic errors; plasma-centre roles as their own function family;
> language identification and partial multilingual tagging; AstraZeneca's capped sitemap
> recorded as partial; text-free reproducibility of every derived table; bootstrap
> intervals for distinctive terms; a coverage-bias report. Still open and unchanged in
> priority: a human check of labels, the terms of use, section-aware tagging, a pharma-only
> filter for conglomerate sites, Novartis's teaser descriptions, evergreen postings.
>
> **Update after the second review (2026-12-14,
> [`docs/reviews/2026-12-14-round2.md`](reviews/2026-12-14-round2.md)).** Done: a run-wide
> request cap; evergreen and non-pharma flags with filters (keyword rules, unvalidated);
> Novartis flagged as a teaser source; job-seeker filters and a feed of new postings; a
> detection-rate estimate per route and a sensitivity table for the closure rule; duration
> estimates withheld until they have a risk set. New on the list: validate the segment and
> evergreen rules with labels; find a better route for Abbott or mark its listing partial
> for good; fix the hour of the scheduled crawl (or record crawl time and use it);
> multi-location copies are still counted once each.

## 1. Next four weeks: make the measurements trustworthy

1. **Validate what Claude wrote.** Re-label the 125 gold titles blind; label 300 postings
   for ontology precision/recall with a second annotator (report Cohen's kappa); replace
   the development-set scores in `docs/methodology.md` with held-out ones.
2. **Weekly route check.** Re-verify each registry route (`atlas coverage`, crawl-health),
   update `status`/`evidence`. Workday: Vertex throttled a full enumeration on day one
   even at a 6-second pace; re-check on a weekday with `--recheck-gated`, and record what
   happens, whatever it is. Do not escalate beyond a polite retry.
3. **Fix known data-quality gaps** (see BUILD_REPORT / issues): capped sitemaps
   (AstraZeneca lists 500 URLs), locale duplicates (J&J, GSK, Abbott), whole-conglomerate
   sites (Abbott, Bayer, Merck KGaA) needing a pharma-only filter, plasma-centre roles
   (CSL, Grifols), non-English postings.
4. **Read the terms of use** of each career site and vendor API; record the result.
5. **Section-aware tagging.** Tag title, "requirements" section and full text separately,
   as the research ontology seed recommends: a modality in the requirements means more
   than one in a company paragraph.

## 2. One to three months: first real findings

- Posting-duration differences by function and modality once enough closures exist
  (durations need at least 8-12 weeks of history to say anything).
- A public "methods note": how much naive counts overstate demand (reposts, multi-location
  duplicates, evergreen requisitions), with numbers from this dataset.
- Validation against outside signals: do modality shifts in postings precede pipeline
  disclosures, deals, or site announcements? This is the claim that would make the project
  interesting, and it is currently untested.
- Storage: delta-encode snapshots or archive old months (about 1 GB per year otherwise).

## 3. Coverage

- Ask the companies without a permitted route (Pfizer, Gilead, Regeneron, Biogen, Vertex,
  Viatris, Otsuka, Ipsen, Menarini, ...) for a feed or written permission. A short, polite e-mail
  from a university address is the legitimate way to get past a gate.
- Japan- and China-based hiring is mostly on separate portals; decide explicitly whether
  it is in scope.
- Mid-cap biotechs on Greenhouse and Lever are easy to add (the adapters exist) and are
  where modality bets show up first.

## 4. Startup / commercial angles, assessed honestly

**What exists already.** Lightcast, LinkUp, Revelio Labs and others sell job-posting data
with a decade of history across all industries; LinkedIn Talent Insights covers pharma
employers directly. A pharma-only scraper with weeks of history does not compete with them
on coverage or history.

**Where a narrow product could be different.**

- *Science-level tags.* Generic vendors classify to occupation codes; none publishes a
  validated "modality x technique x therapeutic area" layer. That is the only defensible
  asset here, and it is worth something only once its precision is measured.
- *Lifecycle quality.* Explicit handling of truncation, censoring, reposts and gated
  crawls is better methodology than most commercial feeds document.

**Who might pay, and why they might not.**

| Buyer | Would use it for | Reality check |
|---|---|---|
| Biotech/pharma competitive-intelligence teams | early signal on a rival's modality or site build-out | they already buy broader CI tools; need proof that the signal leads public news |
| Specialist recruiters | which skills are scarce where | small budgets; LinkedIn is "good enough" |
| Life-science real estate / site selection | hub growth | wants all employers in a region, not the top 50 |
| Hedge funds (alt data) | hiring as a leading indicator | demand history, point-in-time integrity, legal diligence and coverage of Pfizer et al. that this dataset cannot offer today |
| Universities / career offices | what industry asks of PhDs | will not pay much; good for visibility |

**Constraints that a business would hit immediately.** Access is at the sites' discretion
(16 of 50 are unreachable today and that can change either way); description text cannot be
resold without licences; a paid product needs terms-of-use review per source and probably
licensed data for the gated employers.

**Assessment.** As of December 2026 this is a strong research and portfolio project and a
weak business. The honest path to finding out whether it is more: run it daily for a
quarter, validate the tags, and test one falsifiable claim ("a shift in modality mix
precedes X by N weeks"). If that holds, the natural first product is a quarterly report or
an academic data partnership, not a subscription feed.

## 5. Engineering backlog

- Cox models with company strata and time-varying covariates (or adopt `lifelines`).
- Interval-censored duration estimates (Turnbull). Since the review, durations use the mean
  of the closure interval instead of its upper end, which is enough while crawls are daily.
- Per-language ontology (skills have no translations yet) and per-language boilerplate.
- Flag evergreen / "talent community" postings (they are not vacancies and never close).
- Parse the page body where the JSON-LD description is a teaser (Novartis).
- Geocoding to metro areas (offline gazetteer) for proper hub analysis.
- mypy in CI (the code is typed; a few `# type: ignore` remain).
- Registry self-discovery: follow apply links from the career site to detect a tenant move.
