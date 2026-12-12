# Front-end data contract (schema version 1.0)

The dashboard is a static shell (`*.html`, `assets/`) that reads the JSON files below from
`data/`. A later design pass may replace every HTML/CSS/JS file as long as it keeps reading
these files. The Python side (`talent_atlas/site/build.py`) owns the files; bump
`SCHEMA_VERSION` and this document on any breaking change. `tests/test_e2e_offline.py`
checks the keys listed here.

Conventions: dates are `YYYY-MM-DD` strings; missing values are `null`; shares are
fractions in [0, 1]; `company` is the registry slug and `name` its display name; all text
is untrusted and must be inserted with `textContent`, never `innerHTML`.

## `data/meta.json`

```
{ "schema_version": "1.0", "generator": "pharma-talent-atlas 0.1.0",
  "generated_at": ISO-8601, "data_through": date, "simulated": bool,
  "counts": { "companies_with_data", "postings_tracked", "postings_open", "postings_closed",
              "postings_with_description", "crawl_days", "repost_links" },
  "coverage": { "companies", "by_coverage": {ok, untested, no_permitted_route},
                "ok_by_route": {adapter: n} } }
```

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
  first_crawl, last_crawl }
```

## `data/company/{slug}.json`

```
{ company, name,
  stock_flow:    [ { date, stock, inflow, outflow } ],   // + "dropped" if the builder emits it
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
{ summary: [ { group_type, group, name, n, events, left_truncated, median_days, q25_days, s30, s60, s90 } ],
  curves:  { "group_type:group": [ { t, survival, ci_low, ci_high, n_at_risk, n_events } ] },
  tests:   { n_postings, n_usable, n_excluded_unknown_origin,
             logrank_company?, logrank_function?, logrank_seniority?: { statistic, dof, p_value, groups } } }
```

`group_type` is `all | company | function | seniority`.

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
{ columns: ["company","title","function","seniority","city","country","first_seen",
            "last_seen","status","posted_date","modalities","apply_url"],
  rows: [ [ ... ] ], names: { slug: name }, truncated: bool, total: int }
```

Never contains description text. `apply_url` points to the employer's own page.

## `data/downloads.json` and `downloads/`

`[ { name, rows, columns, csv_bytes, parquet_bytes } ]`; files are
`downloads/{name}.csv` and `downloads/{name}.parquet`. Columns are defined in
`docs/data_dictionary.md`.
