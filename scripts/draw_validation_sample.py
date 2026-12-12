#!/usr/bin/env python
"""Draw the stratified random sample used for tag validation (reproducible: fixed seed).

    python scripts/draw_validation_sample.py --data-dir data --n 60 --seed 20261212 --out sample.csv

Frame: postings with a fetched description in ``data/derived`` (run ``atlas run-all`` first).
Strata: predicted function family, proportional allocation with a floor of 2 per family
(largest-remainder rounding). The output holds identifiers and the machine tags only; the
judge reads the original posting (``apply_url``) or the locally stored description text.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


def allocate(sizes: pd.Series, n: int, floor: int = 2) -> dict[str, int]:
    quota = sizes / sizes.sum() * n
    alloc = quota.apply(lambda q: max(floor, int(q)))
    while alloc.sum() > n:  # the floors over-spent: take from the largest strata
        alloc[alloc.idxmax()] -= 1
    remainders = (quota - quota.astype(int)).sort_values(ascending=False)
    for name in remainders.index:
        if alloc.sum() >= n:
            break
        alloc[name] += 1
    return {str(k): int(v) for k, v in alloc.items()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--seed", type=int, default=20261212)
    ap.add_argument("--out", default="validation_sample.csv")
    args = ap.parse_args()
    derived = Path(args.data_dir) / "derived"
    post = pd.read_parquet(derived / "postings.parquet")
    feats = pd.read_parquet(derived / "features.parquet")
    hits = pd.read_parquet(derived / "ontology_hits.parquet")
    df = post.merge(feats.drop(columns=["company"]), on="posting_key")
    frame = df[df["has_description"]].sort_values("posting_key").reset_index(drop=True)
    alloc = allocate(frame["function"].value_counts().sort_index(), args.n)
    parts = [
        frame[frame["function"] == fn].sample(n=k, random_state=args.seed) for fn, k in sorted(alloc.items())
    ]
    sample = pd.concat(parts).sort_values(["function", "posting_key"])
    mods = (
        hits[hits["facet"] == "modality"].groupby("posting_key")["concept_id"].apply(lambda s: "|".join(sorted(s)))
    )
    sample["modalities"] = sample["posting_key"].map(mods).fillna("")
    cols = ["posting_key", "company", "title", "department", "apply_url", "function", "function_source",
            "seniority", "modalities", "min_degree", "max_degree", "phd_mentioned", "is_english",
            "description_hash"]
    sample[cols].to_csv(args.out, index=False)
    print(f"frame: {len(frame)} postings with a description; allocation: {alloc}")
    print(f"wrote {args.out} ({len(sample)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
