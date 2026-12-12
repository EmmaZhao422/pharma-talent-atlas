# Design decisions: Pharma Talent Atlas dashboard

Written by Claude (an AI model) on 2026-12-12 during the design pass, at Emma Zhao's
direction. This is the record of what was chosen and why, so a later edit can keep the
logic or break it on purpose. The pass changed presentation only: the Jinja templates in
`src/talent_atlas/site/templates/`, and `atlas.css`, `charts.js`, `app.js` and the font
files in `src/talent_atlas/site/static/`. It reads the same JSON files
(`docs/data_contract.md`); `build.py` and the data contract are untouched. One small
workflow was added, `.github/workflows/site.yml`, which rebuilds the site from committed
data and publishes it; it never crawls.

## Subject, audience, job

- Subject: a daily record of public job postings at the largest pharma companies, with
  posting lifecycles and machine-made tags.
- Audience: a competitive-intelligence analyst who wants to know who is hiring for
  what. A second reader is judging the work and looks for whether the limits are stated.
- Job of the overview, in the first five seconds:
  1. How much is here, from how many companies, as of when? One sentence, built from
     the data, is the page's headline.
  2. How much is missing? A coverage ledger: one square per registry company, grouped
     by the route in use, 34 filled of 50.
  3. What is being hired for? Pooled bars by function and by modality, then one small
     panel per company with the same functions in the same order.
  4. What can this record not say yet? A list of what each analysis needs, with one
     crawl day marked against it.
  5. Where next? Companies, Explorer, Postings, Downloads.

## Direction: a sibling of the personal site

Emma's personal site (emmazhao422.github.io) is "an analyst's annotated brief": a
reading column with a margin of annotations, condensed Archivo headings, STIX Two Text
for running text, green-grey paper, bottle-green ink, one accent. The Atlas keeps that
language:

1. **Three zones.** A gutter holds section names, the middle holds the work, the right
   margin holds notes. The margin is where the caveats live, next to what they qualify.
   Below 84rem notes fold under their section; below 60rem the section name sits on top.
2. **The headline is a sentence with the numbers in it**, rendered by the template from
   `meta.json`, so it appears before any script runs.
3. **A filled mark is covered, a ring is not.** The personal site uses a filled dot for
   "mine" and a ring for "not mine". Here a filled square is a company the crawler can
   read, a ring is one it cannot, and a half-filled square is the one company with
   partial data and no permitted route (Vertex).
4. **Ruled rows and strips, not cards.** Headline counts are a ruled strip in which
   every figure carries what it counts and how to read it.

## Tokens

Paper, sheet, ink, muted and rule are the personal site's values. Each product in the
family has its own accent; the personal site's is carmine, the Event Radar's is scope
amber, the Atlas's is survey blue (the ink that marks water on a survey map).

| Name | Light | Dark | Role |
|---|---|---|---|
| Paper | `#f1f4ee` | `#14211c` | page background |
| Sheet | `#fafbf7` | `#1b2b25` | tables, plots |
| Wash | `#e7ece4` | `#22352d` | table header, row hover |
| Ink | `#14221c` | `#e8eee6` | text, heavy rules, the simulated-data banner |
| Muted | `#4d5c55` | `#a6b5ac` | notes, scope lines |
| Rule | `#c7d0c6` | `#34483e` | hairlines |
| Accent, text-safe | `#1d4fc4` | `#9fbcff` | link underlines, hover |
| Accent, as a mark | `#257de0` | `#338ced` | bars, covered squares, active section, focus ring; also series 1 |
| Highlighter | `#dbe6fa` | `#223a6b` | caveat callouts |
| Negative | `#b3124c` | `#ff8fb4` | failed crawls only |
| De-emphasis | `#7f8f86` | `#6f8177` | rings, form borders |

Type: **Archivo** (variable width and weight, set condensed at width 76 to 88) for
headlines, navigation, labels, figures, tables and notes; **STIX Two Text** for running
text and the methodology. Both are self-hosted WOFF2 under the SIL Open Font License,
copied flat into `site/static/` (served from `assets/`). No request leaves the site.

Motion: one moment. On the overview the coverage squares are laid down in rank order.
Everything else is a short colour transition. All of it is off under
`prefers-reduced-motion`.

## Charts

Categorical colours are the dataviz reference order, re-validated against this site's
plot surface with the palette validator (OKLab distances, Machado 2009 colour-vision
simulation, adjacent pairs):

| Mode | Palette (slots 1 to 8) | Bands | Worst CVD pair | Worst normal pair | Contrast |
|---|---|---|---|---|---|
| Light on `#fafbf7` | `#257de0 #f47230 #00b894 #f2a600 #ee7fac #008a17 #6a4ce2 #ec4647` | pass | 11.8 (target 8) | 20.5 (floor 15) | four slots under 3:1, so every multi-series chart has a legend and a table view |
| Dark on `#1b2b25` | `#338ced #e76624 #00a888 #d28e05 #e24d8b #0aac23 #9887ef #eb6263` | pass | 10.1 | 21.1 | all at least 3:1 |

| Chart | Form and why |
|---|---|
| Coverage ledger | A unit chart: 50 squares, one per registry company, in rows by route. Counting squares is exact, and each square is a company you can hover or open. The registry table further down is its accessible twin. |
| Function, seniority, modality, skill, area, hubs, terms | Ranked horizontal bars in HTML: one hue (the categories have no order of their own, so colour is not spent on rank), 10 px marks with a rounded data end, the value at the tip, a tooltip for the note, a table view. On a phone the bar drops under its name instead of truncating it. |
| Company by company | Small multiples: one panel per company, the eight largest functions in the same order and on the same scale, so shapes compare. One hue. Twelve panels to start (six on a phone), a button for all. |
| Weekly series, durations | Lines and step curves, 2 px, an end dot with a surface ring, a legend above for two or more series, a crosshair tooltip that lists every series, a table view. |
| Series colours in the Explorer | Colour follows the entity. The series set and its order come from all companies pooled, so a function keeps its colour when the company filter changes. |
| Empty time-based charts | A ghost frame: the axes the chart will have, no data, and a note that says what is missing, why, and what it needs. Nothing is simulated. |
| Headline counts | Figures in a ruled strip, proportional numerals. Four numbers do not need a chart. |

## Tables

One component (`Atlas.dataTable`): sticky header, sortable headings that are real
buttons with `aria-sort`, numeric columns right-aligned with tabular figures, optional
search, paging, width hints per column. A table that fits lets its header stick to the
window; one that does not scrolls inside its own frame with the first column pinned.
On a phone, text-heavy tables (registry, crawl health, downloads) fold into labelled
blocks, and the postings table folds into a title line and one run-on line of fields.

## Where each caveat lives

Nothing was removed. Each statement moved next to the thing it qualifies.

| Statement | Where |
|---|---|
| Day one of the record; durations need roughly 8 to 12 weeks | First margin note on the overview; the "crawl day" headline count; "What the record can say so far"; every empty time-based chart |
| Postings are not hires | Second margin note on the overview; footer of every page; margin of the durations page |
| Coverage is partial and the gaps are not random; a block is a stop sign | Margin of the coverage ledger; the ledger itself |
| Counts are postings, not people; conglomerate sitemaps; "Other" is large | Margin of "Hiring now" |
| Tags are machine-made; the evaluation is a development-set figure on AI-made labels | Third margin note on the overview; callout above the evaluation table on the terms page, with the pre-tuning scores |
| Text model row is agreement with rules, not accuracy; ontology unmeasured; English only | Margin of the evaluation |
| Description text is not stored or shown; builds without it have no term statistics | Margin and empty state on the terms page; postings and downloads standfirsts |
| Alerts are leads, not findings | Margin of shift alerts; note above the shift-test table |
| A posting closing is not a hire; evergreen postings; closing dates are interval-known | Margin of the durations chart |
| Simulated demo data | Ink banner on every page; the headline says "simulated companies"; a margin note says the registry squares are real |
| First version written by AI and not checked line by line | Footer of every page; the methodology's own status paragraph |

## What changed after checking the plan against the usual defaults

- The first idea for the hero was a row of big-number tiles. That is what the old page
  had and what every dashboard has, so the numbers went into one sentence and the tiles
  became a ruled strip with scope notes.
- Coverage began as a single segmented bar. A bar hides which company is which, so it
  became one square per company.
- An ochre accent was considered and dropped: too close to the Radar's amber. A sienna
  one was dropped for sitting too near the stock "warm clay" accent.
- No cards, no uppercase labels, no monospace data labels, no arrows on links, no
  numbered sections.

## Review rounds (screenshots in `screens/`)

1. **Round 1** (`r1-*`, and `before-*` for the starting point). The ledger and the
   small multiples worked. Problems: the ledger's count sat far from its squares and
   "JSON-LD" broke across lines; captions rendered in the wrong size; company headline
   counts stretched to the height of the margin; two count lines above the postings
   table; "8.09 equally sized sites".
2. **Round 2** (`r2-*`). Fixed those. On phones: the theme button took its own line,
   bar labels were truncated ("CMC and manufactu…"), a posting took nine lines, twelve
   company panels made the page very long. In the simulated build: the lead note still
   said "a single day" with 28 days of data, and the real registry appeared without
   explanation.
3. **Round 3** (`r3-*`, `final-*`). Fixed those. Audit found ghost-chart axis labels at
   2.5:1 (the frame was faded as a whole), empty-state titles that skipped a heading
   level, the footer separator and form borders below contrast; all fixed.

## Checks run

- `docs/design/tools/shoot.py` (Playwright, installed Chrome): every page at 1440, 900
  and 390 px, light and dark, plus the simulated demo; it reports console errors, failed
  requests, requests to other hosts and horizontal overflow. Final run: none of any.
- `docs/design/tools/audit.py`: computed text contrast against the effective background
  for every text node (lowest 6.35:1 in light, 7.77:1 in dark), SVG text contrast, one
  `h1` per page, no skipped heading levels, every control labelled, visible focus
  outline on the first twelve tab stops.
- Palette: table above.
- `pytest tests/test_e2e_offline.py tests/test_registry_site.py` and `ruff check .`
  pass.
- Served from a sub-path (`/pharma-talent-atlas/`) locally and live; all URLs are
  relative.

## Build and publish

The site still comes out of the repository's own command: `atlas build-site` (or
`atlas run-all`) renders the templates and copies `site/static/` to `assets/`. The
`site` workflow runs `atlas run-all` on the committed data and publishes `site/dist` to
`gh-pages` when the templates, assets or methodology change. The scheduled `crawl`
workflow publishes the same way after a crawl.

## Known limits

- Screenshots were taken in Chrome only. Safari and Firefox were not tested.
- No screen-reader pass beyond semantic structure, labels and focus styles; no user
  testing.
- The overview fetches one small JSON file per company (35 today) to pool the function
  and modality bars, because no pooled table exists in the contract. It is about 340 KB
  uncompressed. A pooled file in `build.py` would be cleaner; that is a contract change
  and was left to the owner.
- Each covered square in the ledger is a link and a tab stop (34 of them) and shows its
  note on focus; the uncovered rings are hover-only. The registry table carries the same
  facts for every company.
- The populated line and step charts were checked only on the simulated demo, since the
  real record has one day.
- The terms-page callout quotes the pre-tuning scores (70.4% and 87.2%) from
  `docs/methodology.md`. If that document changes, the template must change with it.
