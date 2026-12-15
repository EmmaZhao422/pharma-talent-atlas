# Front-end data contract (schema version 1.1)

The dashboard is a static shell (`*.html`, `assets/`) that reads the JSON files below from
`data/`. A later design pass may replace every HTML/CSS/JS file as long as it keeps reading
these files. The Python side (`talent_atlas/site/build.py`) owns the files; bump
`SCHEMA_VERSION` and this document on any breaking change. `tests/test_e2e_offline.py`
checks the keys listed here.

Version 1.1 (2026-12-14, review round 2) is additive except for one change of behaviour: the
overview no longer reads one `data/company/{slug}.json` per company; everything it pools
comes from `data/overview.json`. New files: `overview.json`, `flows.json`. New keys are
marked "1.1".

Conventions: dates are `YYYY-MM-DD` strings; missing values are `null`; shares are
fractions in [0, 1]; `company` is the registry slug and `name` its display name; all text
is untrusted and must be inserted with `textContent`, never `innerHTML`.

## `data/meta.json`

```
{ "schema_version": "1.1", "generator": "pharma-talent-atlas 0.1.0",
  "generated_at": ISO-8601, "data_through": date, "simulated": bool,
  "counts": { "companies_with_data", "postings_tracked", "postings_open", "postings_closed",
              "postings_with_description", "crawl_days", "repost_links",
              // 1.1:
              "postings_listed_latest", "postings_pending_close", "closed_flagged",
              "evergreen_open", "non_pharma_open", "new_48h" },
  "coverage": { "companies", "by_coverage": {ok, untested, no_permitted_route},
                "ok_by_route": {adapter: n} } }
```

`postings_open` counts every posting not yet confirmed closed. `postings_listed_latest` is
the part of it that the latest crawl of its company actually listed; `postings_pending_close`
is the part missing from that crawl and waiting for a second complete crawl. `new_48h`:
open postings first seen on the latest two calendar days of the record, first-crawl stock
excluded.

`simulated: true` means the build contains the offline demo timeline; the UI must show a
prominent banner.

## `data/crawl_health.json`

```
{ "latest":   [ { company, name, ats, crawl_date, status, gated, reported_total, fetched,
                  completeness, details_fetched, details_pending, requests, runner, notes,
                  days_by_status: {status: n} } ],
  "daily":    [ { date, complete?, partial?, gated?, failed?, skipped? } ],
  "registry": [ { company, name, rank, coverage, route, routes: [ {ats, status, evidence} ] } ],
  "coverage": same object as meta.coverage }
```

`status` is one of `complete | partial | gated | failed | skipped`; `coverage` one of
`ok | untested | no_permitted_route`.

## `data/companies.json`

Array, one object per company with data:

```
{ company, name, open_postings, rd_open, with_description, tracked_total, closed_total,
  new_28d, median_days, hhi, top_site, implied_duration_days, top_modalities: [label],
  first_crawl, last_crawl,
  // 1.1:
  listed_latest, pending_close, closed_flagged, non_pharma_open, unclear_segment_open,
  evergreen_open, desc_median_chars, thin_descriptions: bool, unstable_listing: bool, returns }
```

`thin_descriptions` is true when the median description this source exposes is shorter than
1,500 characters (a teaser): tags from descriptions are then missing for most of its
postings. `unstable_listing` is true when the route's complete crawls demonstrably miss live
postings (`detection` table); `returns` counts postings that vanished from a complete crawl
and came back.

## `data/overview.json` (1.1)

Everything the overview pools across companies, in one file:

```
{ open_postings: int,
  function_totals: [ { function, postings } ],            // open postings, descending
  modality_totals: [ { concept_id, label, postings } ],   // open postings mentioning it
  function_mix:    { slug: { function: postings } },      // open postings per company
  scope: { segment: { pharma, non_pharma, unclear }, evergreen, listed, pending_close } }
```

## `data/flows.json` (1.1)

```
{ columns: ["company","date","status","runner","fetched","stock","inflow","inflow_reposts",
            "inflow_older_posted_date","outflow","outflow_flagged","arrivals_truncated",
            "dropped","baseline"],
  rows: [ [ ... ] ],                 // one per company and calendar day since its first crawl
  names: { slug: name },
  closure: { closed, by_flag: { none, never_described, relisted, unstable_listing },
             pending_close,
             sensitivity: [ { company: "(all)", close_after, vanish_guard, posting_days, closed,
                              pending_close, reopened, closures_per_1000_posting_days } ],
             detection:   [ { company, name, ats, complete_days, interior_days, known_alive,
                              missed, detection_rate, miss_rate, miss_rate_low, miss_rate_high,
                              open_postings, false_closures_per_day_independent,
                              false_closures_per_day_persistent, new_postings,
                              new_with_older_posted_date, unstable_listing } ],
             vanish_guards: [ { company, ats, n_vanish_guards, last_vanish_guard } ] },
  feed: { days: 7,
          columns: ["company","title","function","seniority","city","region","country",
                    "first_seen","posted_date","posted_date_precision","min_degree","remote",
                    "modalities","segment","is_evergreen","repost","listed","apply_url"],
          rows: [ [ ... ] ] } }      // open postings first seen in the last `days` days
```

`status` / `runner` / `fetched` are null on a day without a crawl record. `baseline: true`
marks a company's first crawl day: its stock is in `arrivals_truncated` and the UI must not
present `inflow` / `outflow` of that day as zero hiring. The latest day always has
`outflow` 0, because a closure needs a second complete crawl. The feed never contains
postings from a company's first crawl day (they are left-truncated, not new).

## `data/company/{slug}.json`

```
{ company, name,
  stock_flow:    [ { date, stock, inflow, outflow,       // 1.1 adds the next five
                     arrivals_truncated, inflow_reposts, inflow_older_posted_date,
                     outflow_flagged, baseline } ],
  velocity:      [ { week, function, new_postings, closed_postings } ],
  function_mix:  [ { function, postings } ],
  seniority_mix: [ { seniority, postings } ],
  concepts:      [ { facet, concept_id, label, postings, share } ],      // open postings
  hubs:          [ { site, country, postings, share } ],
  hub_summary:   { postings, n_sites, hhi, effective_sites, top_site, top_site_share, unknown_share },
  similar:       [ { rank, other, other_name, similarity } ],
  terms:         [ { rank, term, z, count_group, count_rest } ],
  survival:      [ { t, survival, ci_low, ci_high, n_at_risk } ] }       // KM steps; S(0)=1 implied
```

## `data/explorer.json`

```
{ labels:    { "facet:concept_id": label },
  demand:    [ { facet, period_start, company, concept_id, mentions, new_postings, share } ],
  velocity:  [ { week, company, function, new_postings, closed_postings } ],
  alerts:    [ { company, facet, concept_id, k_recent, n_recent, k_baseline, n_baseline,
                 share_recent, share_baseline, rate_ratio, z, p_value, q_value, direction, alert } ],
  companies: [ { company, name } ] }
```

`company` may be `"(all)"` (all companies pooled). `facet` is
`modality | skill | therapeutic_area`.

## `data/survival.json`

```
{ summary: [ { group_type, group, name, n, events, left_truncated, median_days, q25_days, s30, s60, s90,
               trusted_through_days } ],          // 1.1
  curves:  { "group_type:group": [ { t, survival, ci_low, ci_high, n_at_risk, n_events } ] },
  tests:   { n_postings, n_usable, n_excluded_unknown_origin,
             observation_days, min_at_risk, min_events,          // 1.1
             logrank_company?, logrank_function?, logrank_seniority?: { statistic, dof, p_value, groups } } }
```

`group_type` is `all | company | function | seniority`. Since 1.1 a group is listed only
with at least 20 postings and 10 observed closures, curve points stop where fewer than 20
postings are at risk, `median_days`, `q25_days` and `s30/60/90` are null beyond that point
(`trusted_through_days`), and log-rank tests are absent before 28 days of record.

## `data/terms.json`

```
{ groups: { "company:slug" | "function:name": [ { rank, term, z, delta, count_group, count_rest } ] },
  topics: [ { topic, terms, share } ],
  names:  { slug: name },
  classifier_eval: { gold_rules: { n, function: {accuracy, macro_f1, per_class}, seniority: {...} },
                     silver_cv:  { cv, n, accuracy, macro_f1, per_class }, model_applied? } }
```

## `data/postings.json`

Column-oriented to keep it small:

```
{ columns: ["company","title","function","seniority","city","region","country","first_seen",
            "last_seen","status","posted_date","min_degree","remote","modalities","flags",
            "apply_url"],                       // region, min_degree, remote, flags: 1.1
  rows: [ [ ... ] ], names: { slug: name }, truncated: bool, total: int }
```

`flags` is a string of one-letter codes, empty for most rows: `e` standing ("evergreen")
requisition, `n` non-pharma business, `u` business unclear (conglomerate), `p` open but
missing from the latest crawl, `r` repost of an earlier posting, `t` already open at the
first crawl (its `first_seen` is an upper bound, not an opening date), `f` closed with a
closure flag other than `none`. The Postings page keeps its filters in the query string
(`q, loc, c, f, s, deg, m, new, status, pharma, noever`), the New and closed page likewise
(`q, new, f, m, c, country, all, co`).

Never contains description text. `apply_url` points to the employer's own page.

## `data/downloads.json` and `downloads/`

`[ { name, rows, columns, csv_bytes, parquet_bytes } ]`; files are
`downloads/{name}.csv` and `downloads/{name}.parquet`. Columns are defined in
`docs/data_dictionary.md`.
