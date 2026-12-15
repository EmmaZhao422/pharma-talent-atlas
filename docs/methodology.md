# Methodology

This page states exactly what Pharma Talent Atlas measures, how, and where the measurement
is weak. It is rendered into the dashboard's Methodology page. Section order follows the
pipeline: crawl, lifecycle, extraction, analytics.

Status of this document: written by Claude (an AI model) on 2026-12-12 together with the
first version of the code. Formulas are implemented as written here and covered by unit
tests against hand-computed examples (`tests/test_analytics.py`, `tests/test_lifecycle.py`,
`tests/test_extraction.py`). The *substantive* choices (thresholds, ontology, class
definitions) have not been validated by a domain expert.

## 1. What is observed

One observation is: on crawl date `d`, company `c` listed posting `k` with content `x`.

- **Source.** Public career pages and public posting APIs only, reached through routes the
  site offers to automated clients (robots.txt-listed sitemaps, schema.org JobPosting
  markup, vendor posting APIs that answer normally). See `docs/legal_ethics.md`.
- **Unit.** A *posting*: `posting_key = company:route:source_id`, where `source_id` is the
  ATS-native id. A requisition advertised in several cities may be one posting or several,
  depending on the ATS (see *duplicates* below).
- **Cadence.** One crawl per company per day. A crawl has a status:

| Status | Meaning | Is absence informative? |
|---|---|---|
| `complete` | enumeration finished and matches the total the source reports (>= 98%) | yes |
| `partial` | some postings fetched; enumeration known to be incomplete | no |
| `gated` | the host answered with a bot challenge, HTTP 429 or 403; we stopped | no |
| `failed` | errors (5xx, malformed payload) | no |
| `skipped` | no permitted route, or robots.txt disallows it | no |

"Complete" is a strong claim, because it lets absence count as evidence. A crawl is
downgraded to `partial` whenever that claim is not safe:

- **drop guard:** the number of postings falls below half of the previous snapshot (a real
  collapse is confirmed by the next day's crawl; a silent pagination failure is not mistaken
  for 500 closures);
- **empty enumeration:** zero postings is never recorded as "complete, nothing open". An
  empty sitemap, an error page served with HTTP 200 and a changed URL scheme all look like
  that;
- **identifier discontinuity:** fewer than 20% of the previous snapshot's ids are present
  (the site changed its id or URL scheme);
- **capped listing:** the source lists at most N postings (`listing_cap` in the registry;
  AstraZeneca's sitemap lists exactly 500 URLs). A posting that rotates out of a capped list
  has not closed, so such a crawl is `partial` by construction and that company never
  produces closures or durations;
- a sitemap document that could not be read, or is not a sitemap, and an exhausted request
  budget during enumeration.

A bot-challenge page is recognised by its own markers (Cloudflare, Akamai, Imperva,
PerimeterX, DataDome, AWS WAF, Workday's "Security Check") whatever the HTTP status, also
when it is served as `robots.txt`, as a sitemap or as a job page, and makes the crawl
`gated`. The tests in `tests/test_crawl_storage.py` and `tests/test_http_robots.py` drive
each of these cases and assert that nothing is closed.

For sitemap routes the "reported total" is the number of job URLs in the sitemap, so
`complete` means "we read the whole sitemap", which is weaker than an ATS-reported total.
When a sitemap lists one posting id under several locales, the English page is kept.

**Detail fetching.** List endpoints rarely carry the description. A detail page is fetched
when a posting is new, when its list-level fields changed, when it has no description yet,
or when its description is older than 14 days (refresh). Consequence: an edit that only
touches the description is detected with a delay of up to 14 days.

## 2. Posting lifecycle

For each route stream (company, route) let the crawl days be `d_1 < d_2 < ...` with
statuses as above.

- `first_seen(k)`, `last_seen(k)`: first and last day on which `k` was present.
- **Closure rule.** `k` is closed when it is absent from `N = 2` consecutive *complete*
  crawls. Partial, gated and failed days in between neither count nor reset the counter;
  any reappearance resets it. `closed_at` is the date of the first of those complete
  crawls. The true closing time lies in the interval `(last_seen, closed_at]`; its width is
  stored as `close_uncertainty_days` (1 day with uninterrupted daily crawls). Durations use
  the mean of the candidate days, `last_seen + (width + 1) / 2`, which equals `closed_at`
  when the width is 1. In the review's simulation with weekend gaps and random outages the
  upper end is late by 0.5 days on average and the mean-of-interval rule by less than 0.1.
- **Mass disappearance.** If more than 10% per elapsed day of the postings listed on the
  stream's previous informative day (and at least 20 of them) are missing from a complete
  crawl, that day does not count towards `N`. It is remembered as the first day of
  absence, so once `N` later complete crawls confirm it, `closed_at` and the interval are
  what they would have been without the guard: the guard costs one extra day until a mass
  closure is confirmed, and nothing in dating. Reason: on the third crawl day one listing
  (Abbott) omitted 465 of 2,060 postings, while 48 postings it had omitted the day before
  were back. Under the plain rule one more such day closes hundreds of live postings.
  Guarded days are counted per stream (`streams.n_vanish_guards`). The threshold is a
  judgement, not an estimate: on the same day the largest ordinary one-day loss at any
  other company was 9% (6 of 65 postings) and 8% among companies with more than 100.
- **Returns.** A posting that was missing from a complete crawl and is listed again while
  still open is a *return* (`n_returns`). It is direct evidence that a complete crawl
  missed a live posting; section 4.7 turns the counts into a detection rate per route.
- **Re-opening.** If a closed `k` reappears, a new *spell* starts; the posting row reports
  the first spell's `first_seen` and the last spell's end, so the gap counts as open time
  (`n_spells` > 1 marks these; `spells` has the detail).
- **Left truncation.** `left_truncated = true` means the opening day cannot be dated:
  the posting was first seen before any complete crawl of its stream existed, or more than
  3 days after the previous complete crawl (a crawl outage: it opened on some day of the
  gap), or on the day of an identifier discontinuity. Such postings are not counted as
  inflow. Their opening date is unknown unless the ATS reports a trustworthy posting date.
- **Right censoring.** A posting still open at the last crawl is censored at `last_seen`.
  If a company switches route, postings of the old route are censored
  (`censored_route_change`), not closed.
- **Identifier discontinuity.** If on one informative day fewer than 20% of a stream's
  open postings (at least 20) are present while at least half as many unseen ids appear,
  the site changed its id scheme inside the same adapter. The vanished ids are censored
  (`censored_id_change`), the new ones are left-truncated; a migration is neither a mass
  closure nor a hiring wave.
- **Stale.** An open posting that has not been observed for 14 days (measured against the
  end of all data) and was never confirmed closed, because its stream became gated, is only
  partially crawled or is capped, has status `stale`. It is censored at `last_seen` and is
  not counted as open.
- **Time origin.** `start_date = posted_date` when the ATS-reported date is `exact` or
  `relative` (e.g. Workday "Posted 3 Days Ago") and not after `first_seen`; otherwise
  `first_seen`. A date that is only an upper bound ("Posted 30+ Days Ago", sitemap
  `lastmod`) is never used as an origin. Left-truncated postings without a trustworthy
  origin have `origin_known = false` and are excluded from duration analysis.
- **Versions.** A change of the content hash (title, locations, employment type, remote
  flag, department, description hash) opens a new version. The first arrival of a
  description is a `backfill`, not an `edit`. A description that changes on the same day as
  the posting's URL is a `page_switch`: the crawler read another page of the same posting
  (the English page instead of the German one, a canonical URL), which is not evidence of
  an edit by the employer. Of the 575 description changes between the first three crawl
  days, 491 were page switches (405 at one company whose sitemap was regenerated). The
  remaining 84 "edits" still include changes caused by the scrubber fix made between the
  local first crawl and the first runner crawl; they cannot be told apart from real edits.
- **Closure flags.** Every closed posting carries `closure_flag`: `never_described` (its
  detail page was never read, because it answered 404 / 410 or was still queued: it was
  listed, but may have been dead before the first crawl), `relisted` (the same title at
  the same place appeared under a new id within 7 days, or the repost detector linked a
  new posting to it), `unstable_listing` (its route's detection rate is below 99%, section
  4.7), or `none`. The first that applies is kept. A flag is a reason for doubt, not a
  verdict; `none` is still not a hire.
- **Date bumps.** If an exact posting date moves forward by >= 7 days while the id stays
  the same, the ATS "refreshed" the posting; counted in `n_date_bumps`, origin unchanged.

### Reposts and duplicates

Counting postings naively overstates demand in two ways.

*Reposts.* A requisition is closed and re-opened under a new id. Posting `b` is linked to an
earlier posting `a` of the same company (`repost_of`) when (i) `a` closed between 60 days
before and 14 days after `b` first appeared, (ii) they share a location (or neither has
one), and (iii) their descriptions are near-identical: Jaccard similarity of word
5-shingle sets

```
J(A, B) = |A ∩ B| / |A ∪ B|
```

is at least 0.80 when the normalised titles are equal and at least 0.95 otherwise
(companies reuse templates across different roles). Candidate pairs come from exact
normalised-title blocking plus MinHash locality-sensitive hashing (64 permutations, 16
bands of 4), which finds near-identical texts whose titles differ. For a random
permutation `π`, `P[min π(A) = min π(B)] = J(A, B)` (Broder 1997). Chains of reposts share
a `lineage_id`. Without description text only "same title and location" is available; such
links are marked `title+location` and are weaker.

*Multi-location duplicates.* Postings of one company with the same normalised title and
identical description hash are grouped (`duplicate_group`). Analytics do not collapse them
automatically; geographic analysis uses fractional location weights instead.

## 3. Extraction

Everything that needs the description *text* is computed once, when the text has just been
crawled, and stored as derived facts in `data/features/` (extractor version 0.2.1): ontology
hits, degree / experience / pay facts, the language, the description's **term set** and its
repost **sketch**. Everything else on this page is computed from those stored facts. A
build from a fresh clone of the repository, which has no description text, therefore gives
exactly the same tables as a build on the machine that crawled (there is a test). In the
first version the distinctive terms, the topics, the function model and text-based repost
links were computed from text, and the first site published by CI had lost all four.

### 3.1 Boilerplate removal

A paragraph is boilerplate for a company if, after normalisation (letters only), it occurs
in at least `max(5, 20%)` of that company's distinct descriptions, or if it matches a short
list of generic EEO / benefits / legal patterns. Paragraphs shorter than 40 characters are
never learned (section headings). Paragraphs containing a pay range are kept aside for the
salary parser. Concept tags, degrees and experience use the remaining *core* text. Without
this step every posting of a company "mentions" whatever its About-us paragraph lists.

A second, **strict** set additionally removes paragraphs that recur under at least
`max(8, 4%)` of the company's distinct two-word title stems (benefit lists, "connect with us
on Facebook", regional company introductions): text that sits in a few percent of the
postings but under dozens of unrelated kinds of job. The strict set is used for the term
statistics only. It is deliberately not used for concept tags, because a site or programme
description ("our radioligand therapy plant") also recurs under many titles and is what
makes a quality-assurance posting there a radioligand posting.

### 3.2 Function family and seniority

Thirteen function classes: research, clinical_development, cmc_manufacturing, quality,
regulatory, medical_affairs, safety_pv, data_computational, commercial, engineering_it,
corporate, donor_center (plasma-donation-centre staff: phlebotomists, donor-centre
technicians, medical screeners; about 1,300 postings at CSL, Grifols and Takeda that the
first version counted as manufacturing), other. Ten seniority levels: intern, postdoc,
entry, mid, senior, principal, manager, director, executive, unknown.

1. **Rules**: ordered regular expressions on the title (first match wins), then the ATS
   department as a fallback. A specific department ("Information Technology") overrules a
   generic title word ("Lab IT System Engineer"), and a title that only says what kind of
   work it is ("Program Manager", "Training") takes its function from the department.
   Titles in German, French, Spanish, Portuguese, Italian, Chinese and Japanese are covered
   for the commonest words only.
2. **Model**: TF-IDF + multinomial logistic regression with balanced class weights, trained
   on the rule labels ("silver" labels) using the title and the description's term set, and
   applied only to postings the rules could not place, when the predicted probability is at
   least 0.5.

Conventions worth knowing: a sales representative titled "Account Manager" or "Specialty
Business Manager" is `mid`, not `manager`; a bare "Head of ..." is `director` ("Global Head",
VP and C-level are `executive`); trainee and graduate programmes are `entry`, not `intern`.

**How accurate are the tags?** Three sources, in decreasing order of trust:

- *AI-judged samples of real postings* (`docs/reviews/validation_2026-12-12.csv`,
  `scripts/validation_report.py`). A reviewer model (Claude) read each sampled posting and
  judged each assigned tag; "abstentions" (`other`, `unknown`, no degree found) are not
  counted. Sample A: 60 postings, stratified by predicted function, tags as first
  published. Sample B: 40 fresh postings, tags after the fixes that sample A prompted.
  The table below this list has the figures.
- *Rules vs. gold titles.* 125 real titles from the first crawl, labelled by Claude without
  seeing the rule output (`resources/gold_titles.jsonl`). Before any tuning the rules
  scored 70.4% on function and 87.2% on seniority; after tuning on the same titles 80.8% /
  95.2% (a development-set figure). After the review-round changes they score 80.0% /
  92.8%: the gold set still labels "Key Account Manager" as `manager` and "Head of ..." as
  `executive`, the two conventions the review changed. A person should settle both.
- *Model vs. silver labels.* Company-grouped cross-validation (no company in both train and
  test): 68% agreement with the rules on an unseen employer. This is not accuracy.

Share of assigned tags judged right, with Wilson 95% intervals (AI-judged):

| Field | Sample A (n=60, before fixes) | Sample B (n=40, after fixes, held out) |
|---|---|---|
| function | 42/55 = 76% (64–86) | 34/37 = 92% (79–97) |
| seniority | 43/49 = 88% (76–94) | 37/38 = 97% (87–99) |
| lowest degree | 34/43 = 79% (65–89) | 31/32 = 97% (84–99) |
| modality, per tag | 16/25 = 64% (45–80) | 13/16 = 81% (57–93) |

Read these as: precision only (what a tag misses was not measured); small samples; judged
by an AI, not by a person; the strata are proportional to predicted function with a floor
of two, so the pooled figures are close to, but not exactly, population precision. The
errors found in sample B were fixed afterwards as well (extractor 0.2.1), and no third
sample was drawn, so the current rules have no clean estimate of their own.

### 3.3 Ontology matching

`resources/ontology.yaml` defines three facets (modality, skill/technique, therapeutic
area), each concept with regex patterns. Rules: patterns are wrapped in word boundaries;
`cs:` patterns are case-sensitive (acronyms such as ADC, PK, SAS); matching runs on the
title and on the core text; a match is dropped when

- a negation cue ("no", "not", "without", "excluding", ...) precedes it within 40
  characters in the same sentence;
- (modality only) it is an item in a list of industries or a portfolio phrase: "pharma,
  biotech or medical device sales", "the pharmaceutical or vaccine industry", "medicines and
  vaccines", or its sentence describes the whole company ("our portfolio spans ...", "in
  more than 160 countries"). Every wrong modality tag in sample A was of this kind;
- it falls inside a concept's `exclude` phrase ("hepatitis vaccine program" for employees,
  "COVID-19 vaccine requirement").

Known weaknesses: skill and therapeutic-area concepts are unvalidated (no precision or
recall per concept); modality precision is the sample figure above and its recall is
unknown; a mention is not a requirement ("our oncology portfolio" in a finance posting
counts as oncology); short acronyms are still risky. The list guards cost recall: a medtech
posting whose only device mention is "medical device industry experience" gets no tag.

**Languages.** 20% of the descriptions with text are not English (Chinese 5%, German 5%,
French 3%, Japanese 2%, Spanish 2%, others). `lang` holds an ISO 639-1 guess (script first,
then function words). The ontology runs on every language, and international terms (ADC,
mRNA, CAR-T, radioligand) match anywhere, but only a few modality words have translations
and skills have none; degree words are covered for nine languages. Non-English postings are
therefore under-tagged and are left out of the term statistics.

**One company's descriptions are teasers.** Novartis job pages expose a truncated summary
as the JSON-LD description (median 688 characters against 5,000 to 8,000 elsewhere), so
skills, modalities and degrees are badly under-detected for Novartis. Not fixed.

### 3.4 Requirements and pay

- Degrees: doctorate, MD, PharmD, DVM, JD, masters, bachelors, associate, high school;
  `min_degree` is the lowest level that qualifies, `max_degree` the highest mentioned. In
  the usual ladder "Bachelor's and 2 years OR high school diploma and 6 years" the lowest
  level is high school (the first version reported bachelors). "Physician", a bare
  "Master" ("Master Data") and "MS" in a list of US states are not degrees.
- Experience: every "N years" figure with an experience cue nearby; `min_years` / `max_years`.
- Pay: only explicit *ranges* with a currency and a pay cue are parsed (US pay-transparency
  text, structured `baseSalary`). Hourly ranges are annualised with 2,080 hours. Coverage is
  therefore concentrated in US states with disclosure laws and is not a salary survey.

### 3.5 Distinctive terms (Fightin' Words)

**Unit and vocabulary.** A document is a distinct English description. Its **term set** is
the set of terms of a fixed public vocabulary that occur in its strict-core text: 4,000
unigrams and bigrams that occurred in at least 25 descriptions from at least 3 companies on
2026-12-12 (`resources/term_vocab.txt`, append-only). A term set has no order and no
counts: the text cannot be rebuilt from it, and a string that is specific to one employer
(a recruiter's name, an internal project) is not in the vocabulary at all. The count of a
term in a group is the number of the group's descriptions that contain it.

For group `i` (a company, a function) versus all other groups `j`, with counts `y`, totals
`n` and prior pseudo-counts `a_w` (`a_0 = Σ a_w`), Monroe, Colaresi & Quinn (2008):

```
δ_w   = log[(y_wi + a_w) / (n_i + a_0 − y_wi − a_w)] − log[(y_wj + a_w) / (n_j + a_0 − y_wj − a_w)]
σ²_w ≈ 1/(y_wi + a_w) + 1/(y_wj + a_w)
z_w   = δ_w / σ_w
```

The prior is informative: `a_w = 1000 · (corpus frequency of w)`. It shrinks rare words,
whose raw log-odds are wild, and common words, which carry no signal. A term must occur in
at least 5 of the group's descriptions.

**Uncertainty.** The analytic `z` treats every count as an independent draw. Postings are
not independent: one template is advertised in 200 sales territories, and `z` then reports
template wording with great confidence. Each top term therefore also gets a **cluster
bootstrap** interval: inside every group, clusters (two-word title stems, i.e. kinds of
job) are resampled with replacement 200 times, δ is recomputed, and the 2.5% / 97.5%
percentiles are reported as `delta_lo` / `delta_hi`. `stable` is false when the interval
includes 0. On the 2026-12-12 data 18 of 1,410 top terms are unstable. What the interval
does not cover: the choice of vocabulary, boilerplate that survived, and the fact that a
company's list mostly shows how it writes adverts.

An NMF topic model (TF-IDF of the term sets, 12 topics) is provided as an exploratory view.

## 4. Analytics

### 4.1 Velocity and stock/flow

Per company and day `t`: `stock_t` = postings with `first_seen <= t` and not closed by `t`;
`inflow_t` = postings first seen on `t`, excluding left-truncated ones; `outflow_t` =
postings with `closed_at = t`. Identity (unit-tested):

```
stock_t = stock_{t−1} + inflow_t + truncated_arrivals_t − outflow_t − dropped_t
```

`dropped_t` = postings that leave our view without an observed closure (censored by a route
or id change, or stale), on the day after `last_seen`. Without it a company that switches
route is counted twice from the switch on.

The daily table also splits out the parts of each flow that deserve a discount:
`inflow_reposts` (new ids linked to an earlier posting), `inflow_older_posted_date` (new
ids whose employer-reported exact posting date is two or more days before `first_seen`:
the job was open earlier and missing from the listing, or was re-listed) and
`outflow_flagged` (closures with a flag other than `none`). `baseline` marks a company's
first crawl day, on which no flow is observable. Three more things to keep in mind when
reading a day: (1) closures are dated on the first complete crawl without the posting but
only counted once confirmed, so the latest day always shows 0 and the count of a day can
still rise by the next crawl; (2) crawls do not happen at a fixed hour (the scheduler
started them 14 to 17 hours late on the first two days), so a "day" is 21 to 27 hours;
(3) the first crawl ran on a local machine and the later ones on GitHub's runners. The
same 33 routes were complete on all three days and no host gated the runners, so there is
no route difference between day 1 and days 2 and 3; the differences that did matter are
listed in `docs/reviews/2026-12-14-round2.md`.

**Open versus listed.** `status = open` means "not yet confirmed closed". On any day some
open postings are missing from the latest crawl and wait for confirmation
(`pending_close`), and a capped listing rotates postings out without closing them. The
site therefore reports two numbers: open, and of those the postings actually listed on the
latest crawl of their company.

Weekly velocity = new postings per ISO week by company and function, excluding
left-truncated postings and detected reposts. Turnover uses Little's law as a cross-check:
`implied duration = mean stock / mean daily outflow` (valid only near steady state).

### 4.2 Posting duration (survival analysis)

Each posting contributes `(entry, exit, event)` in days since `start_date`: `entry` is its
age at `first_seen` (0 unless left-truncated), `exit` its age at `closed_at` (event) or at
`last_seen` (censored). With distinct event times `t_j`, `d_j` closures at `t_j` and risk
set `n_j = #{i : entry_i < t_j <= exit_i}`:

```
Ŝ(t) = Π_{t_j <= t} (1 − d_j / n_j)                          (Kaplan–Meier, delayed entry)
Var[Ŝ(t)] ≈ Ŝ(t)² Σ_{t_j <= t} d_j / (n_j (n_j − d_j))        (Greenwood)
```

with log(−log) 95% bands. Ignoring left truncation overstates durations because postings
that closed before the first crawl are never seen (length-biased sampling); a simulation in
the test-suite shows a naive median 1.5x too large. Groups are compared with the K-sample
log-rank test, recomputing risk sets at every event time so that delayed entry is handled.
A small Cox proportional-hazards fitter (Breslow ties, delayed entry) is available in
`analytics/survival.py` for covariate-adjusted comparisons; it is not used on the dashboard.

**What is published, and from when.** A Kaplan-Meier step computed from a handful of
postings at risk is noise. With delayed entry the risk set at small ages is tiny in the
first weeks (only postings that the employer dated a few days before a crawl are "at risk"
at age 5), and on the third crawl day the first version published "median 8 days" for one
company from 7 closures. Since the second review: a group is listed only with at least 20
postings and 10 observed closures; curve points, quartiles, the median and S(30/60/90) are
published only up to the last event time with at least 20 postings at risk
(`trusted_through_days`); log-rank tests are not run before 28 days of record; and the
page carries a "not reliable yet" notice until 56 crawl days exist. Early closures are the
shortest-lived postings of the first day's stock, not a sample of postings.

Caveats specific to durations: closing dates are interval-censored (we use the mean of the
interval, see section 2);
a closure is not a hire; evergreen requisitions never close; with delayed entry the curve
is conditional on surviving to the smallest entry age, and early risk sets can be tiny.

### 4.3 Geographic concentration

Each posting spreads one unit of weight evenly over its locations. With site shares `s_i`
of a company's open postings: `HHI = Σ s_i²`, effective number of sites `= 1/HHI`.
Postings without a parsed location are excluded and reported as `unknown_share`.

### 4.4 Demand index and shift alerts

Demand index: share of a period's *new* postings in a group that mention a concept. Shares,
not counts, so a hiring surge or freeze does not read as a modality shift.

Shift alert: compare a recent window with a baseline window (28 vs. 84 days once 16 weeks
of history exist; otherwise the last third vs. the first two thirds). With `k_r` mentions
in `n_r` recent postings and `k_b` in `n_b` baseline postings, under equal Poisson rates

```
k_r | (k_r + k_b)  ~  Binomial(k_r + k_b, n_r / (n_r + n_b))
```

which gives an exact two-sided p-value for small counts (Przyborowski & Wilenski 1940).
P-values over all (company, concept) pairs are adjusted with Benjamini–Hochberg; an alert
needs `q <= 0.10`, a rate ratio of at least 1.5x either way, at least 20 new postings in
each window and at least 5 mentions. Alerts are leads for a human to read postings, not
findings.

### 4.5 Company similarity

Company-by-concept matrix of shares of postings mentioning each skill or modality, smooth
IDF `ln((1+N)/(1+df)) + 1` over companies, cosine similarity between rows.

### 4.6 Coverage bias

Every share on the dashboard is computed among the covered companies' postings. A third of
the registry's 50 companies is missing, and not at random: mostly companies whose only
known route is a gated Workday tenant and companies headquartered in China, India and
Japan. `analytics/coverage_bias.py` reports, for each headline share `p` (function
families, the main modalities), three things, regenerated in
[`docs/coverage_bias.md`](coverage_bias.md) and downloadable as `coverage_bias`:

- a **post-stratified** share: strata are headquarters region x rank tier; each covered
  company is weighted by `N_h / n_h` (registry companies in its stratum over covered ones).
  This removes bias only if missing companies resemble covered ones in the same stratum;
- **worst-case bounds** that assume nothing about the missing companies (Manski 1989):
  if a share `m` of all postings sits at missing companies, the population share lies in
  `[p(1 − m), p(1 − m) + m]`. `m` is unknown and is imputed by giving each missing company
  the mean posting count of the covered companies in its stratum (24.5% on 2026-12-12); the
  bounds are also given for `m/2` and `2m`;
- the **leave-one-company-out** range of the observed share.

On 2026-12-12: R&D functions are 16.1% of covered open postings, 16.2% post-stratified,
between 12.2% and 36.6% in the worst case, and 15.3% to 16.8% when any one company is left
out. The first two being close says the covered strata look alike, not that the missing
companies would.

### 4.7 How reliable is "absent from a complete crawl"?

The closure rule assumes that a complete crawl lists every open posting. For 31 of the 33
covered routes "complete" means "the whole sitemap was read", which says nothing about
whether the sitemap is complete. `analytics/detection.py` measures it from the capture
histories in the snapshots, in the manner of capture-recapture models (Cormack 1964; Jolly
1965; Seber 1965):

- A posting listed on some crawl before day `t` and on some crawl after it was alive on
  day `t` (the sources do not close and re-open an id within days). On a complete crawl of
  day `t` it is either listed or missed. Pooled over the interior complete crawls of a
  stream, `detection_rate = 1 − missed / known_alive` estimates the per-crawl detection
  probability `p` of that route, with a Wilson 95% interval. Because only postings known
  to be alive enter, the estimate does not depend on how many postings close.
- A live posting is wrongly closed under "absent from N complete crawls in a row" with
  probability `(1 − p)^N` if misses are independent between days and up to `1 − p` if a
  miss persists (the same sitemap shard stays broken). Both are reported per route, scaled
  by the listing size (`false_closures_per_day_independent`, `..._persistent`). The truth
  is between them, and a few days of data cannot say where.
- A route with `miss_rate > 1%` and at least 5 misses is marked `unstable_listing`; its
  closures are flagged and the site labels the company.

First reading (three crawl days, one interior complete crawl per route): 19,588 postings
known alive, 58 missed, pooled detection 99.70%. 48 of the 58 misses are Abbott's (96.8%,
interval of the miss rate 2.4% to 4.3%); five other routes missed 1 to 4 postings each and
27 missed none. For Abbott that means between 2 and 54 wrong closures a day under `N = 2`
if nothing guarded against it. A second, independent sign of the same leak: 164 of
Abbott's 265 "new" ids carry an employer posting date at least two days older than the day
they were first seen. Limits: the estimate sees only misses that are followed by a return
inside the record, so a posting that is dropped from a listing and never comes back is
indistinguishable from a closure (the estimate is a lower bound on the miss rate); it
needs three crawl days per route; and a partial crawl never enters.

`closure_sensitivity` reruns the engine with `N = 1, 2, 3`, with and without the
mass-disappearance guard, and reports closures, postings still pending, closures that the
data later contradicted (`reopened`) and closures per 1,000 posting-days. With three crawl
days: `N = 1` without the guard closes 1,468 postings, 58 of which were back the next day;
`N = 2` closes 201 without the guard and 195 with it, none contradicted yet; `N = 3`
closes none because the record is too short. The table is the honest answer to "how much
of the closure count is the rule?": a factor of seven between `N = 1` and `N = 2` on these
days. It will be more informative once postings have had time to return after two misses.

### 4.8 Scope flags: non-pharma businesses and standing requisitions

`segment` (`pharma`, `non_pharma`, `unclear`) and `is_evergreen` are keyword rules on the
title and the employer's department label (`extract/scope.py`). Four covered sites list a
whole conglomerate (Abbott, Bayer, Johnson & Johnson, Merck KGaA); a posting there is
`non_pharma` only if its title or department names a non-pharma business (medical devices,
diagnostics, nutrition, crop science, electronics), `pharma` if it names a pharma one, and
`unclear` otherwise. Plasma-donor-centre staff are `non_pharma`; every other posting is
`pharma`. `is_evergreen` is set by title phrases ("talent community", "future
opportunities", "expression of interest", "Initiativbewerbung", a trailing "- Pipeline")
or by an employer posting date more than 365 days before the posting was last seen. A drug
"pipeline" in a title does not match. On 2026-12-14: 2,304 open postings non-pharma, 3,507
unclear, 92 standing requisitions. **Neither rule has been validated against labels.**
They were written by reading the titles of the four companies; the `unclear` class is 51%
to 84% of those companies' postings, so the pharma-only filter removes what is surely
outside and keeps the rest. Counts on the site include all of them unless a filter says
otherwise.

A separate, measured property: a company whose descriptions have a median length under
1,500 characters is marked `thin_descriptions` (today only Novartis: median 619
characters, 82% under 1,000). Its pages expose a teaser, so modality, skill and degree
tags are missing for most of its postings and its shares are not comparable with other
companies'. Nothing can be done about that from the page the route reads.

### 4.9 Tracing a number back to its source

Every figure on the site can be followed to the files it came from, without the network.
Worked example, "195 confirmed closed" on the overview (2026-12-14):

1. **Site to table.** The tile is `meta.json: counts.postings_closed`, which is the number
   of rows with `status = 'closed'` in the `postings` download (Downloads page,
   `postings.parquet` or `.csv`; columns in `docs/data_dictionary.md`). Each row has
   `posting_key`, `first_seen`, `last_seen`, `closed_at`, `closure_flag` and `apply_url`.
   `duckdb -c "select closure_flag, count(*) from 'postings.parquet' where status='closed' group by 1"`
   gives the breakdown shown on the New and closed page.
2. **Table to snapshots.** Pick a key, for example `gsk:phenom:445111`, and run
   `atlas trace gsk:phenom:445111` in a clone of the repository. It prints every crawl day
   of the company, the crawl status and runner, whether that day's snapshot lists the
   posting, the file it is stored in (`data/snapshots/<date>/<company>.jsonl.gz` or
   `.delta.jsonl.gz`, reconstructed and hash-checked), and what the engine concluded. For
   this key: listed on 2026-12-12 (complete, local), not listed on 2026-12-13 and
   2026-12-14 (both complete, GitHub runner), hence closed on 2026-12-13 with a one-day
   interval. `atlas trace <apply_url>` works too.
3. **Snapshot to the original posting.** The snapshot row and the table carry `apply_url`,
   the employer's own page. For a closed posting that page should answer "not found"; for
   an open one it is the posting. The description text itself is not in the repository.
4. **Rebuild.** `atlas run-all` on the clone regenerates `postings.parquet` byte for byte
   from the committed snapshots and features (there is a test), so the published table
   can be checked against the published code.

What cannot be traced: the description text behind a tag (not redistributed; the tag and
the term set are), and the first crawl's raw pages (never stored).

## 5. Caveats that apply to everything

1. **Postings are not hires.** A posting can be filled internally, cancelled, kept open as a
   pipeline, or cover several hires.
2. **Coverage is partial and not random.** See the Overview page: companies whose only
   route is gated (most Workday-only tenants) are missing, as is most hiring in Japan and
   China. Never read totals as "the top 50"; section 4.6 says how far off a share can be.
3. **History starts on 2026-12-12.** Everything open that day is left-truncated; durations
   and trends need months of uninterrupted crawling.
4. **ATS quirks.** Sitemap caps, locale duplicates, title changes that alter ids on some
   sites, relative dates, staggered description refresh.
5. **Language.** One description in five is not English. Titles, degree words and a few
   modality words are recognised in the commonest other languages; skills are not, and
   non-English text is left out of the term statistics (section 3.3).
6. **Multiple testing and forking paths.** Many groups, many concepts; FDR control covers
   the alert table only, not ad-hoc slicing of the data.

## References

- Benjamini, Y. & Hochberg, Y. (1995). Controlling the false discovery rate. *JRSS B* 57(1).
- Broder, A. (1997). On the resemblance and containment of documents. *Compression and
  Complexity of Sequences*.
- Cormack, R. M. (1964). Estimates of survival from the sighting of marked animals.
  *Biometrika* 51(3/4).
- Cox, D. R. (1972). Regression models and life-tables. *JRSS B* 34(2).
- Gebru, T. et al. (2021). Datasheets for datasets. *Communications of the ACM* 64(12).
- Greenwood, M. (1926). The natural duration of cancer. *Reports on Public Health and
  Medical Subjects* 33.
- Jolly, G. M. (1965). Explicit estimates from capture-recapture data with both death and
  immigration: stochastic model. *Biometrika* 52(1/2).
- Kaplan, E. L. & Meier, P. (1958). Nonparametric estimation from incomplete observations.
  *JASA* 53(282).
- Mantel, N. (1966). Evaluation of survival data and two new rank order statistics.
  *Cancer Chemotherapy Reports* 50(3).
- Monroe, B. L., Colaresi, M. P. & Quinn, K. M. (2008). Fightin' Words: lexical feature
  selection and evaluation for identifying the content of political conflict. *Political
  Analysis* 16(4).
- Przyborowski, J. & Wilenski, H. (1940). Homogeneity of results in testing samples from
  Poisson series. *Biometrika* 31(3/4).
- Seber, G. A. F. (1965). A note on the multiple-recapture census. *Biometrika* 52(1/2).
- Wilson, E. B. (1927). Probable inference, the law of succession, and statistical
  inference. *JASA* 22(158).
- Tsai, W.-Y., Jewell, N. P. & Wang, M.-C. (1987). A note on the product-limit estimator
  under right censoring and left truncation. *Biometrika* 74(4).
- Koster, M. et al. (2022). RFC 9309: Robots Exclusion Protocol.

References are cited from memory of the standard literature; volume and page details should
be checked before they are used in a paper.
- Manski, C. F. (1989). Anatomy of the selection problem. *Journal of Human Resources* 24(3).
- Li, P. & König, A. C. (2010). b-Bit minwise hashing. *WWW 2010*.
- Wilson, E. B. (1927). Probable inference, the law of succession, and statistical inference.
  *JASA* 22(158).
- Efron, B. & Tibshirani, R. (1993). *An Introduction to the Bootstrap*. Chapman & Hall
  (cluster / block resampling for dependent observations).

(The four references above were added in the 2026-12-12 review, also from memory: check
them before citing, like the rest of this list.)
