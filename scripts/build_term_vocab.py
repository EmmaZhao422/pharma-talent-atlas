#!/usr/bin/env python
"""(Re)build ``src/talent_atlas/resources/term_vocab.txt`` from locally stored description text.

    python scripts/build_term_vocab.py --data-dir data [--size 4000] [--min-docs 25] [--min-companies 3]

Needs ``data/descriptions`` (not in the repository). The vocabulary is append-only: existing
lines keep their position (ids are line numbers and are stored in ``data/features``); terms
that newly qualify are appended, most frequent first, up to ``--size`` lines in total.

A term qualifies if it occurs in at least ``--min-docs`` English descriptions from at least
``--min-companies`` different companies, counted after boilerplate removal and PII scrubbing.
The company rule keeps employer-specific strings (a recruiter's name, a site code) out.
"""

from __future__ import annotations

import argparse
import collections
from pathlib import Path

import pandas as pd

from talent_atlas.extract.boilerplate import fit_boilerplate, title_stem
from talent_atlas.extract.fightin_words import tokenize
from talent_atlas.storage.snapshots import DescriptionStore
from talent_atlas.textutil import is_english, scrub_pii

OUT = Path(__file__).resolve().parents[1] / "src" / "talent_atlas" / "resources" / "term_vocab.txt"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--size", type=int, default=4000)
    ap.add_argument("--min-docs", type=int, default=25)
    ap.add_argument("--min-companies", type=int, default=3)
    args = ap.parse_args()
    store = DescriptionStore(Path(args.data_dir) / "descriptions")
    post = pd.read_parquet(Path(args.data_dir) / "derived" / "postings.parquet")
    stems_by_hash: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    for company, h, title in zip(post["company"], post["description_hash"], post["title"], strict=True):
        if isinstance(h, str):
            stems_by_hash[(company, h)].add(title_stem(title or ""))
    df: collections.Counter[str] = collections.Counter()
    companies: dict[str, set[str]] = collections.defaultdict(set)
    n_docs = 0
    for company in store.companies():
        texts = {h: scrub_pii(t) for h, t in store.load(company).items()}
        order = sorted(texts)
        boiler = fit_boilerplate([texts[h] for h in order], stems=[stems_by_hash[(company, h)] for h in order])
        for h in order:
            core = boiler.split(texts[h], strict=True)[0]
            if not is_english(core or texts[h]):
                continue
            n_docs += 1
            for term in set(tokenize(core)):
                df[term] += 1
                companies[term].add(company)
    existing = [t for t in OUT.read_text(encoding="utf-8").split("\n") if t] if OUT.exists() else []
    have = set(existing)
    fresh = [
        t for t, n in sorted(df.items(), key=lambda kv: (-kv[1], kv[0]))
        if n >= args.min_docs and len(companies[t]) >= args.min_companies and t not in have
    ]
    vocab = existing + fresh[: max(0, args.size - len(existing))]
    OUT.write_text("\n".join(vocab) + "\n", encoding="utf-8")
    print(f"{n_docs} English descriptions, {len(df)} distinct terms; vocabulary: {len(existing)} kept "
          f"+ {len(vocab) - len(existing)} new = {len(vocab)} terms -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
