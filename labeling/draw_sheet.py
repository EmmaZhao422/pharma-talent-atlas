#!/usr/bin/env python
"""Draw the blind, stratified sheet of postings for human labeling (docs/labeling.md).

    atlas run-all                       # derived tables from the committed data
    python labeling/draw_sheet.py       # refuses to overwrite an existing sheet

Frame: postings in ``data/derived`` (built from committed snapshots and features) that
have a fetched description, are open and were seen on the latest crawl day (so the link
is likely to work), are written in English or Chinese (the labeler reads both), and were
not used to tune the rules: the 100 AI-judged postings of
``docs/reviews/validation_2026-12-12.csv`` and the titles of
``resources/gold_titles.jsonl`` are excluded. One posting per company and title.

Strata: company x function.
1. The 100 items are allocated to the 13 predicted function families in proportion to
   the frame, with a floor of 2 per family and largest-remainder rounding (the rule of
   ``scripts/draw_validation_sample.py``).
2. Inside a family the companies take turns: the companies that have postings in the
   family are put in a seeded random order and each gives one random posting per round
   until the family's quota is filled. No company can dominate a family.
The rows are then shuffled so that the order says nothing about the stratum.

Consequence: pooled agreement on this sheet is not weighted to the population (small
companies and small families are over-represented on purpose). The manifest records the
frame and sample size of every cell, so weights can be computed.

Writes three files into ``labeling/``:

* ``sheet.json``            served to the browser: id, title, company, location, link.
                            **No machine label.**
* ``machine_labels.json``   the tagger's labels at draw time. Stays in the repository
                            for ``scripts/score_human_labels.py``; never published.
* ``manifest.json``         seed, frame, allocation, commit and fingerprint of the rules,
                            extractor version, SHA-256 of both files above.

Written by Claude (an AI model), 2026-12-14.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "labeling"
RULE_FILES = ("src/talent_atlas/extract/classify.py", "src/talent_atlas/extract/ontology.py",
              "src/talent_atlas/extract/requirements.py", "src/talent_atlas/extract/pipeline.py",
              "src/talent_atlas/extract/boilerplate.py", "src/talent_atlas/resources/ontology.yaml")
LANGS = ("en", "zh")


def allocate(sizes: dict[str, int], n: int, floor: int = 2) -> dict[str, int]:
    """Proportional allocation with a floor and largest-remainder rounding."""
    total = sum(sizes.values())
    quota = {k: v / total * n for k, v in sizes.items()}
    alloc = {k: min(sizes[k], max(floor, int(q))) for k, q in quota.items()}
    while sum(alloc.values()) > n:  # the floors over-spent: take from the largest strata
        alloc[max(sorted(alloc), key=lambda k: alloc[k])] -= 1
    for k in sorted(quota, key=lambda k: (-(quota[k] - int(quota[k])), k)):
        if sum(alloc.values()) >= n:
            break
        if alloc[k] < sizes[k]:
            alloc[k] += 1
    return dict(sorted(alloc.items()))


def rules_fingerprint(root: Path = ROOT) -> str:
    h = hashlib.sha256()
    for rel in RULE_FILES:
        h.update(rel.encode())
        h.update((root / rel).read_bytes())
    return h.hexdigest()


def load_frame(data_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, int]]:
    derived = data_dir / "derived"
    post = pd.read_parquet(derived / "postings.parquet")
    feats = pd.read_parquet(derived / "features.parquet")
    hits = pd.read_parquet(derived / "ontology_hits.parquet")
    df = post.merge(feats.drop(columns=["company"]), on="posting_key")
    steps = {"postings": len(df)}
    latest = df["last_seen"].astype(str).max()
    df = df[df["has_description"] & (df["status"] == "open") & (df["last_seen"].astype(str) == latest)]
    steps["with description, open, seen on " + latest] = len(df)
    df = df[df["lang"].isin(LANGS)]
    steps["description in English or Chinese"] = len(df)
    with open(ROOT / "docs" / "reviews" / "validation_2026-12-12.csv", encoding="utf-8", newline="") as fh:
        judged = {r["posting_key"] for r in csv.DictReader(fh)}
    gold = {json.loads(line)["title"].strip().casefold()
            for line in (ROOT / "src/talent_atlas/resources/gold_titles.jsonl").read_text("utf-8").splitlines()
            if line.strip() and not line.startswith("#")}
    df = df[~df["posting_key"].isin(judged) & ~df["title"].str.strip().str.casefold().isin(gold)]
    steps["not in the AI-judged samples or the gold titles"] = len(df)
    df = df.sort_values("posting_key")
    df = df[~df.assign(t=df["title"].str.strip().str.casefold()).duplicated(["company", "t"])]
    steps["one per company and title (the frame)"] = len(df)
    return df.reset_index(drop=True), hits, steps


def draw(frame: pd.DataFrame, n: int, seed: int) -> tuple[list[str], dict[str, int]]:
    rng = random.Random(seed)
    alloc = allocate(frame["function"].value_counts().to_dict(), n)
    chosen: list[str] = []
    for fn, k in alloc.items():
        pools: dict[str, list[str]] = defaultdict(list)
        for key, company in zip(frame.loc[frame["function"] == fn, "posting_key"],
                                frame.loc[frame["function"] == fn, "company"], strict=True):
            pools[company].append(key)
        order = sorted(pools)
        rng.shuffle(order)
        got = 0
        while got < k:
            for company in order:
                if got >= k:
                    break
                if pools[company]:
                    chosen.append(pools[company].pop(rng.randrange(len(pools[company]))))
                    got += 1
    rng.shuffle(chosen)
    return chosen, alloc


def location(row: pd.Series) -> str:
    parts = [str(row[c]) for c in ("city", "region", "country") if isinstance(row[c], str) and row[c]]
    text = ", ".join(parts) if parts else "not stated"
    extra = int(row["n_locations"]) - 1
    return text + (f" (+{extra} more location{'s' if extra > 1 else ''})" if extra > 0 else "")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data-dir", type=Path, default=ROOT / "data")
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=20261214)
    ap.add_argument("--sheet-id", default="atlas-blind-20261214")
    ap.add_argument("--force", action="store_true", help="only before any label has been entered")
    a = ap.parse_args()
    if (OUT / "sheet.json").exists() and not a.force:
        print("labeling/sheet.json exists; not overwriting (redrawing after labels exist would break the evaluation)")
        return 1
    import yaml

    names = {c["slug"]: c["name"] for c in yaml.safe_load((ROOT / "registry/companies.yaml").read_text("utf-8"))["companies"]}
    frame, hits, steps = load_frame(a.data_dir)
    keys, alloc = draw(frame, a.n, a.seed)
    by_key = frame.set_index("posting_key")
    mods = hits[hits["facet"] == "modality"].groupby("posting_key")["concept_id"].apply(lambda s: sorted(set(s))).to_dict()
    items, machine = [], {}
    for key in keys:
        r = by_key.loc[key]
        items.append({"item_id": key, "title": r["title"], "company": names.get(r["company"], r["company"]),
                      "location": location(r), "url": r["apply_url"]})
        machine[key] = {"company": r["company"], "function": r["function"], "function_source": r["function_source"],
                        "seniority": r["seniority"],
                        "min_degree": r["min_degree"] if isinstance(r["min_degree"], str) else "none_stated",
                        "modality": mods.get(key, []), "lang": r["lang"]}
    sheet_text = json.dumps({"schema": "label-sheet/1", "project": "pharma-talent-atlas", "sheet_id": a.sheet_id,
                             "items": items}, ensure_ascii=False, indent=1) + "\n"
    versions = sorted(frame.loc[frame["posting_key"].isin(keys), "extractor_version"].dropna().unique())
    machine_text = json.dumps({"sheet_id": a.sheet_id, "extractor_version": versions, "labels": machine},
                              ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"
    cells = Counter((machine[k]["company"], machine[k]["function"]) for k in keys)
    frame_cells = Counter(zip(frame["company"], frame["function"], strict=True))
    manifest = {
        "sheet_id": a.sheet_id, "drawn_on": "2026-12-14", "seed": a.seed, "n_items": len(keys),
        "rules_commit_at_draw": commit, "rules_fingerprint_sha256": rules_fingerprint(), "rules_files": list(RULE_FILES),
        "extractor_version": versions,
        "snapshot_days": sorted(p.name for p in (a.data_dir / "snapshots").iterdir() if p.is_dir()),
        "frame_steps": steps, "languages": list(LANGS),
        "strata": "company x predicted function; see the docstring of labeling/draw_sheet.py",
        "frame_by_function": dict(sorted(frame["function"].value_counts().to_dict().items())),
        "sample_by_function": alloc,
        "sample_by_company": dict(sorted(Counter(machine[k]["company"] for k in keys).items())),
        "cells": [{"company": c, "function": f, "frame": frame_cells[(c, f)], "sample": n} for (c, f), n in sorted(cells.items())],
        "sheet_sha256": hashlib.sha256(sheet_text.encode()).hexdigest(),
        "machine_labels_sha256": hashlib.sha256(machine_text.encode()).hexdigest(),
        "drawn_by": "Claude (an AI model), at Emma Zhao's direction",
        "note": "sheet.json has no machine label and is the only item file the labeling page loads. "
                "machine_labels.json holds the tagger's labels at draw time and is not published on the site. "
                "Pooled agreement on this sheet is unweighted: small companies and families are over-represented.",
    }
    (OUT / "sheet.json").write_text(sheet_text, encoding="utf-8")
    (OUT / "machine_labels.json").write_text(machine_text, encoding="utf-8")
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"frame {steps}; allocation {alloc}")
    print(f"wrote labeling/sheet.json ({len(keys)} items, {len({m['company'] for m in machine.values()})} companies)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
