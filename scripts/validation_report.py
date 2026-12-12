#!/usr/bin/env python
"""Precision per field with Wilson 95% intervals from the judged validation file.

    python scripts/validation_report.py [docs/reviews/validation_2026-12-12.csv]

The CSV holds one row per judged posting: the machine tags at the time of judging and the
judge's verdict per field (ok / wrong / abstain or none). Precision = ok / (ok + wrong):
postings where the tagger abstained ("other", "unknown", no degree found) are not counted
and are reported as coverage. Modality is counted per tag.
"""

from __future__ import annotations

import csv
import sys
from math import sqrt
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[1] / "docs" / "reviews" / "validation_2026-12-12.csv"


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def report(path: Path = DEFAULT) -> dict[str, dict[str, tuple[int, int, int]]]:
    """``{sample: {field: (ok, judged, postings)}}``."""
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    out: dict[str, dict[str, tuple[int, int, int]]] = {}
    for sample in sorted({r["sample"] for r in rows}):
        part = [r for r in rows if r["sample"] == sample]
        fields: dict[str, tuple[int, int, int]] = {}
        for field in ("function", "seniority", "min_degree"):
            verdicts = [r[f"judged_{field}"] for r in part]
            fields[field] = (verdicts.count("ok"), verdicts.count("ok") + verdicts.count("wrong"), len(part))
        tags = sum(int(r["modality_tags"]) for r in part)
        wrong = sum(int(r["modality_tags_wrong"]) for r in part)
        fields["modality (per tag)"] = (tags - wrong, tags, len(part))
        out[sample] = fields
    return out


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    for sample, fields in report(path).items():
        print(f"sample {sample}")
        for field, (ok, judged, postings) in fields.items():
            lo, hi = wilson(ok, judged)
            print(f"  {field:20s} {ok:3d}/{judged:<3d} = {100 * ok / judged:5.1f}%  "
                  f"Wilson 95% [{100 * lo:4.1f}, {100 * hi:5.1f}]  (judged on {judged} of {postings} postings / tags)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
