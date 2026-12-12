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
  upper end is late by 0.6 days on average and the mean-of-interval rule by less than 0.1.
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
  description is a `backfill`, not an `edit`.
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

### 3.1 Boilerplate removal

A paragraph is boilerplate for a company if, after normalisation (letters only), it occurs
in at least `max(5, 20%)` of that company's distinct descriptions, or if it matches a short
list of generic EEO / benefits / legal patterns. Paragraphs shorter than 40 characters are
never learned (section headings). Paragraphs containing a pay range are kept aside for the
salary parser. All text statistics below use the remaining *core* text. Without this step
every posting of a company "mentions" whatever its About-us paragraph lists.

### 3.2 Function family and seniority

Twelve function classes: research, clinical_development, cmc_manufacturing, quality,
regulatory, medical_affairs, safety_pv, data_computational, commercial, engineering_it,
corporate, other. Ten seniority levels: intern, postdoc, entry, mid, senior, principal,
manager, director, executive, unknown.

1. **Rules**: ordered regular expressions on the title (first match wins), then the ATS
   department as a fallback. Transparent and auditable.
2. **Model**: TF-IDF (1-2 grams, sublinear TF) + multinomial logistic regression with
   balanced class weights, trained on the rule labels ("silver" labels) using title and
   core text, and applied only to postings the rules could not place, when the predicted
   probability is at least 0.5.

Evaluation, reported on the dashboard's Distinctive-terms page:

- *Rules vs. gold titles.* 125 real titles from the first crawl, labelled by Claude without
  seeing the rule output (`resources/gold_titles.jsonl`). Before any tuning the rules
  scored **70.4%** accuracy on function and **87.2%** on seniority. The rules were then
  improved using the errors, after which they score 80.8% / 95.2%. The second pair is a
  development-set figure and is optimistic; the labels have not been checked by a human
  and 125 titles give a 95% interval of roughly +/- 7 points. Treat function family as
  approximately right for large groups and unreliable for small ones.
- *Model vs. silver labels.* Company-grouped cross-validation (no company in both train and
  test). This measures agreement with the rules on an unseen employer, not accuracy.

### 3.3 Ontology matching

`resources/ontology.yaml` defines three facets (modality, skill/technique, therapeutic
area), each concept with regex patterns. Rules: patterns are wrapped in word boundaries;
`cs:` patterns are case-sensitive (acronyms such as ADC, PK, SAS); matching runs on the
title and on the core text; a match is dropped when a negation cue ("no", "not",
"without", "excluding", ...) precedes it within 40 characters in the same sentence.

Known weaknesses: the ontology is unvalidated (no precision/recall per concept yet);
a mention is not a requirement ("our oncology portfolio" in a finance posting counts);
English only, so non-English postings are under-tagged; short acronyms are still risky.

### 3.4 Requirements and pay

- Degrees: doctorate, MD, PharmD, DVM, JD, masters, bachelors, associate, high school;
  `min_degree` is the lowest level mentioned (the usual entry bar), `max_degree` the highest.
- Experience: every "N years" figure with an experience cue nearby; `min_years` / `max_years`.
- Pay: only explicit *ranges* with a currency and a pay cue are parsed (US pay-transparency
  text, structured `baseSalary`). Hourly ranges are annualised with 2,080 hours. Coverage is
  therefore concentrated in US states with disclosure laws and is not a salary survey.

### 3.5 Distinctive terms (Fightin' Words)

For group `i` (a company, a function) versus all other groups `j`, with word counts `y`,
totals `n` and prior pseudo-counts `a_w` (`a_0 = Σ a_w`), Monroe, Colaresi & Quinn (2008):

```
δ_w   = log[(y_wi + a_w) / (n_i + a_0 − y_wi − a_w)] − log[(y_wj + a_w) / (n_j + a_0 − y_wj − a_w)]
σ²_w ≈ 1/(y_wi + a_w) + 1/(y_wj + a_w)
z_w   = δ_w / σ_w
```

The prior is informative: `a_w = 1000 · (corpus frequency of w)`. It shrinks rare words,
whose raw log-odds are wild, and common words, which carry no signal. Terms must occur at
least 5 times in at least 3 of the group's descriptions. Documents are distinct
descriptions (not postings), unigrams and bigrams, core text only.

An NMF topic model (TF-IDF, 12 topics) is provided as an exploratory view only.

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

## 5. Caveats that apply to everything

1. **Postings are not hires.** A posting can be filled internally, cancelled, kept open as a
   pipeline, or cover several hires.
2. **Coverage is partial and not random.** See the Overview page: companies whose only
   route is gated (most Workday-only tenants) are missing, as is most hiring in Japan and
   China. Never read totals as "the top 50".
3. **History starts on 2026-12-12.** Everything open that day is left-truncated; durations
   and trends need months of uninterrupted crawling.
4. **ATS quirks.** Sitemap caps, locale duplicates, title changes that alter ids on some
   sites, relative dates, staggered description refresh.
5. **Language.** Classification, ontology and parsers are English-centric.
6. **Multiple testing and forking paths.** Many groups, many concepts; FDR control covers
   the alert table only, not ad-hoc slicing of the data.

## References

- Benjamini, Y. & Hochberg, Y. (1995). Controlling the false discovery rate. *JRSS B* 57(1).
- Broder, A. (1997). On the resemblance and containment of documents. *Compression and
  Complexity of Sequences*.
- Cox, D. R. (1972). Regression models and life-tables. *JRSS B* 34(2).
- Gebru, T. et al. (2021). Datasheets for datasets. *Communications of the ACM* 64(12).
- Greenwood, M. (1926). The natural duration of cancer. *Reports on Public Health and
  Medical Subjects* 33.
- Kaplan, E. L. & Meier, P. (1958). Nonparametric estimation from incomplete observations.
  *JASA* 53(282).
- Mantel, N. (1966). Evaluation of survival data and two new rank order statistics.
  *Cancer Chemotherapy Reports* 50(3).
- Monroe, B. L., Colaresi, M. P. & Quinn, K. M. (2008). Fightin' Words: lexical feature
  selection and evaluation for identifying the content of political conflict. *Political
  Analysis* 16(4).
- Przyborowski, J. & Wilenski, H. (1940). Homogeneity of results in testing samples from
  Poisson series. *Biometrika* 31(3/4).
- Tsai, W.-Y., Jewell, N. P. & Wang, M.-C. (1987). A note on the product-limit estimator
  under right censoring and left truncation. *Biometrika* 74(4).
- Koster, M. et al. (2022). RFC 9309: Robots Exclusion Protocol.

References are cited from memory of the standard literature; volume and page details should
be checked before they are used in a paper.
