# Human labels: how they are collected and scored

Written 2026-12-14 by Claude (an AI model) at Emma Zhao's direction. Status on that day:
**the tool exists and was tested end to end with a synthetic test file; no person has
labelled anything yet.**

## Why

Every accuracy figure of this project is one AI model agreeing with another, and the AI
judge saw the predicted tag while judging (`docs/reviews/2026-12-12-round1.md`, section 5
and "next five", item 6). This is the first step of the fix: a person labels 100 postings
without seeing the tags. The review asks for about 300 postings and two annotators; 100
by one person is a start, not the end.

## For the labeler (给标注的人)

1. Open <https://emmazhao422.github.io/pharma-talent-atlas/label/>. The Chinese
   instructions are at the top of the page (中文说明在页面顶部).
2. Type a nickname. For each posting, open the original posting (this repository stores
   no description text), then choose function family, seniority, lowest degree and
   modality tags. 30 postings take about 15 minutes; the page saves after every item and
   resumes where you stopped.
3. Do not look the postings up on the Atlas first, and do not open
   `labeling/machine_labels.json`. Tick "already seen" if you had.
4. Press **Export my labels**. Upload the downloaded file to
   [`labeling/submissions/`](../labeling/submissions/): on GitHub open that folder →
   **Add file** → **Upload files** → drop the file → **Commit changes** (direct link:
   <https://github.com/EmmaZhao422/pharma-talent-atlas/upload/main/labeling/submissions>).
   Or hand the file to an AI assistant and ask it to commit it to that folder.
5. Nothing else. A few minutes later [`docs/human_eval/report.md`](human_eval/report.md)
   holds the result, and after the next site build the page says "Human-verified: n=…".

**Two conventions are the labeler's to decide** (review item X5). The rules call a sales
"Key Account Manager" `mid` and a bare "Head of …" `director`; the 125 AI-labelled gold
titles say `manager` and `executive`. The page states the question and does not suggest an
answer. The report has a section that shows what the labeler chose for those titles.

## The sample

`labeling/draw_sheet.py`, seed 20261214, drawn 2026-12-14 from the committed data at
commit `ef9c808` (extractor 0.2.1). `labeling/manifest.json` records the seed, every
filtering step with counts, the allocation, the size of every company × function cell in
the frame and in the sample, a SHA-256 of the rule files and of both output files.

* Frame: 14,442 postings with a description, open, seen on the latest crawl day, in
  English or Chinese, one per company and title, minus the 100 AI-judged postings and the
  125 gold titles that were used to tune the rules.
* Strata: company × predicted function. 100 postings are allocated to the 13 function
  families in proportion to the frame with a floor of 2 (the rule of
  `scripts/draw_validation_sample.py`); inside a family the companies take turns in a
  seeded random order. All 34 covered companies appear.
* Consequences to state with any result: pooled figures are **not weighted** to the
  population; postings in other languages (about 15%) and postings without a fetched
  description are **not covered**; strata use the *predicted* function.

## What is blind, exactly

* The page loads `label/sheet.json` only: posting key, title, company, location, link. A
  test checks that it has no tag.
* `labeling/machine_labels.json` (the tagger's labels frozen at the draw) is in the
  repository for the scoring script and is **not** copied to the site.
* Not blind by force: the same tags are public on the Atlas and in that file. The labeler
  is asked not to look and can flag a posting as seen.
* Nothing is revealed after a posting is submitted. The report has totals and confusion
  tables, never a per-posting comparison, so a second labeler stays blind.

## What happens to a submission

`.github/workflows/human-labels.yml` runs on every push that touches
`labeling/submissions/`: `python scripts/score_human_labels.py` (standard library only; no
network, no crawl, no pipeline stage), then it commits `docs/human_eval/report.md` and
`summary.json` and starts the `site` workflow, which publishes the summary as
`label/human_eval.json`.

Per labeler and per field (function, seniority, lowest degree) the report gives agreement
with a Wilson 95% interval, Cohen's kappa with a bootstrap 95% interval (2,000 resamples,
fixed seed), the confusion table and per-class precision and recall, counted two ways:
over all answered postings (the tagger's `other` / `unknown` / no degree count as its
answer, so misses show) and only where the tagger committed (the repository's earlier
precision convention). Modality tags are multi-label: exact-set agreement, per-tag
precision and recall, kappa over (posting, tag) decisions. With two labelers it adds
inter-annotator agreement and kappa. It also says whether the rule files have changed
since the draw; if they have, the figures describe the old rules and a new sample is needed.

## For a maintainer or an AI assistant taking over

* Engine `labeling/app/label.js` is shared with pharma-event-radar; what is asked is in
  `labeling/app/config.js`, and `tests/test_human_labels.py` checks that its options equal
  `FUNCTIONS`, `SENIORITY` and the ontology's modality concepts.
* Published by `publish_labeling()` in `src/talent_atlas/site/build.py` (skipped for the
  simulated demo).
* The methodology page does not show the human result yet. `label/human_eval.json` has a
  ready sentence in `display` and the numbers in `fields`; wiring it into
  `templates/methodology.html` is open.
* Do not redraw the sheet once a label exists (`draw_sheet.py` refuses without `--force`).
  A changed tagger gets a **new** sheet with a new `sheet_id`; old submissions then fail
  validation on purpose.
* A submission whose labeler id starts with `test` is scored but never counted as human.
  Do not commit one; a test fails if one is present.
* Do not regenerate or "fix" files in `labeling/submissions/`. They are a person's work.

## Not done

* No person has used the page yet; the 15-minutes-per-30 figure is an estimate, and
  reading a full posting may take longer.
* 100 postings, one labeler. The review's target is about 300 and two annotators.
* The one-line definitions next to the options were written by an AI from
  `docs/methodology.md` and have not been reviewed by a person.
* Links were not checked at draw time (that would mean requesting employer pages); some
  postings will have closed. The page has a "Posting gone" box for that.
* Skill and therapeutic-area tags are not on the sheet.
