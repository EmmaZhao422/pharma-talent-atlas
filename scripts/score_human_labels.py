#!/usr/bin/env python
"""Score human labels (exported by the labeling page) against the tagger's labels.

    python scripts/score_human_labels.py        # labeling/submissions -> docs/human_eval

Input: every ``labeling/submissions/*.json`` (one export of the page per file; several
files of one labeler are merged, the newest label per posting wins). The tagger's labels
are the ones frozen at the draw, ``labeling/machine_labels.json``; nothing is fetched
from the network and no pipeline stage is run.

Output, rewritten in full on every run and identical for identical inputs (fixed
bootstrap seed, no clock):

* ``docs/human_eval/report.md``: per labeler and field (function family, seniority,
  lowest degree, modality tags), agreement with a Wilson 95% interval, Cohen's kappa
  with a percentile-bootstrap 95% interval, the confusion table and per-class figures;
  for two labelers, inter-annotator agreement and kappa.
* ``docs/human_eval/summary.json``: the few numbers and the one sentence
  (``display``) that the site shows: "Human-verified: n=..., labeler ..., date ..." or
  "No human labels yet".

Formulas (hand-computed cases are in tests/test_human_labels.py):

* Wilson score interval for k agreements in n (Wilson 1927), z = 1.959964:
  centre = (p + z^2/2n) / (1 + z^2/n), half = z * sqrt(p(1-p)/n + z^2/4n^2) / (1 + z^2/n).
* Cohen's kappa = (p_o - p_e) / (1 - p_e), p_e = sum_k p_human(k) * p_machine(k)
  (Cohen 1960). Undefined (reported as "n/a") when p_e = 1.
* Bootstrap: postings are resampled with replacement 2,000 times; the interval is the
  2.5th to 97.5th percentile of the resampled statistic (Efron & Tibshirani 1993).
* Modality is multi-label. Per tag: precision = tags both chose / tags the tagger chose,
  recall = tags both chose / tags the person chose, each with a Wilson interval; "exact
  set" = share of postings where the two sets are equal; kappa is computed over all
  (posting, tag) yes/no decisions, resampling postings.

Two ways of counting, both reported for the single-label fields:

* *all answered*: every posting the person labelled (not "can't tell"); the tagger's
  abstentions (``other``, ``unknown``, no degree) count as its answer. This includes
  what the tagger missed.
* *where the tagger committed*: the repository's earlier convention
  (scripts/validation_report.py), precision on postings where the tagger did not abstain.

What the report deliberately does not contain: any per-posting comparison (it would
unblind a second labeler). A labeler id that starts with ``test`` marks a test file: it
is scored and shown as TEST, and never counted as a human label in summary.json.

The sample is stratified by company x function and is not weighted back to the
population (labeling/manifest.json has the cell sizes).

Standard library only, so the CI job needs no install. Written by Claude (an AI model)
at Emma Zhao's direction, 2026-12-14.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from math import sqrt
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "pharma-talent-atlas"
LABELER_RE = re.compile(r"^[a-z0-9_-]{1,16}$")
Pair = tuple[str, str]  # (human label, machine label)

# ------------------------------------------------------------------------------------
# statistics
# ------------------------------------------------------------------------------------


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float] | None:
    """Wilson score interval for a proportion k/n; ``None`` when n = 0."""
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def cohen_kappa(pairs: Sequence[Pair]) -> float | None:
    """Cohen's kappa of two raters over the same items; ``None`` when undefined."""
    n = len(pairs)
    if n == 0:
        return None
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in ca) / (n * n)
    if pe >= 1.0:
        return None
    return (po - pe) / (1 - pe)


def bootstrap_ci(units: Sequence[Any], stat: Callable[[Sequence[Any]], float | None], *, n_boot: int = 2000,
                 seed: int = 0) -> tuple[float, float] | None:
    """Percentile 95% interval of ``stat`` over resamples of ``units`` (with replacement)."""
    n = len(units)
    if n < 2:
        return None
    rng = random.Random(seed)
    values = []
    for _ in range(n_boot):
        v = stat([units[rng.randrange(n)] for _ in range(n)])
        if v is not None:
            values.append(v)
    if len(values) < n_boot / 2:  # mostly undefined (one class only): no interval
        return None
    values.sort()
    return values[round(0.025 * (len(values) - 1))], values[round(0.975 * (len(values) - 1))]


def agreement(pairs: Sequence[Pair], *, n_boot: int = 2000, seed: int = 0) -> dict[str, Any]:
    """Agreement, Wilson interval, kappa with bootstrap interval, confusion and per-class figures."""
    n = len(pairs)
    k = sum(a == b for a, b in pairs)
    out: dict[str, Any] = {"n": n, "agree": k, "accuracy": k / n if n else None, "accuracy_ci95": wilson(k, n),
                           "kappa": cohen_kappa(pairs), "kappa_ci95": bootstrap_ci(pairs, cohen_kappa, n_boot=n_boot,
                                                                                    seed=seed)}
    confusion: dict[str, dict[str, int]] = {}
    for a, b in pairs:
        confusion.setdefault(a, {}).setdefault(b, 0)
        confusion[a][b] += 1
    out["confusion"] = {a: dict(sorted(row.items())) for a, row in sorted(confusion.items())}
    per_class = {}
    for c in sorted({a for a, _ in pairs} | {b for _, b in pairs}):
        tp = sum(a == c and b == c for a, b in pairs)
        n_h, n_m = sum(a == c for a, _ in pairs), sum(b == c for _, b in pairs)
        per_class[c] = {"human": n_h, "machine": n_m, "both": tp,
                        "precision": tp / n_m if n_m else None, "recall": tp / n_h if n_h else None}
    out["per_class"] = per_class
    return out


# ------------------------------------------------------------------------------------
# this project's sheet, machine labels and fields
# ------------------------------------------------------------------------------------

ABSTAIN = "cant_tell"
SINGLE_FIELDS = ("function", "seniority", "min_degree")
MACHINE_ABSTAINS = {"function": "other", "seniority": "unknown", "min_degree": "none_stated"}
FIELD_TITLES = {"function": "Function family", "seniority": "Seniority", "min_degree": "Lowest degree",
                "modality": "Modality tags"}
PRIMARY_FIELD = "function"
# the two conventions the round-1 review left to a person (docs/reviews/2026-12-12-round1.md, X5)
CONVENTIONS = {
    "sales titles with 'Account/Territory/Business Manager' (rules say mid; the gold titles say manager)":
        re.compile(r"\b(account|territory|business) manager\b", re.I),
    "'Head of ...' titles (rules say director; the gold titles say executive)": re.compile(r"\bhead of\b", re.I),
}
RULE_FILES_KEY = "rules_files"


def load_sheet(root: Path) -> dict[str, Any]:
    served = json.loads((root / "labeling" / "sheet.json").read_text(encoding="utf-8"))
    return {"sheet_id": served["sheet_id"], "ids": [it["item_id"] for it in served["items"]],
            "title": {it["item_id"]: it["title"] for it in served["items"]}}


def load_machine(root: Path) -> dict[str, dict[str, Any]]:
    """``posting_key -> {function, seniority, min_degree, modality: [...]}`` frozen at the draw."""
    return json.loads((root / "labeling" / "machine_labels.json").read_text(encoding="utf-8"))["labels"]


def integrity_check(root: Path) -> dict[str, Any]:
    """Is the sheet still the drawn one, and have the rules changed since?"""
    man = json.loads((root / "labeling" / "manifest.json").read_text(encoding="utf-8"))
    sha = lambda name: hashlib.sha256((root / "labeling" / name).read_bytes()).hexdigest()  # noqa: E731
    h = hashlib.sha256()
    for rel in man[RULE_FILES_KEY]:
        h.update(rel.encode())
        h.update((root / rel).read_bytes())
    return {"sheet_unchanged": sha("sheet.json") == man["sheet_sha256"],
            "machine_labels_unchanged": sha("machine_labels.json") == man["machine_labels_sha256"],
            "rules_unchanged_since_draw": h.hexdigest() == man["rules_fingerprint_sha256"],
            "extractor_version_at_draw": man["extractor_version"], "rules_commit_at_draw": man["rules_commit_at_draw"]}


def single_pairs(field: str, labels: dict[str, dict[str, Any]], machine: dict[str, dict[str, Any]],
                 *, committed_only: bool = False) -> tuple[list[Pair], dict[str, int]]:
    pairs: list[Pair] = []
    skipped: Counter[str] = Counter()
    for item_id, row in sorted(labels.items()):
        h = row.get(field)
        if not h:
            skipped["not answered"] += 1
        elif h == ABSTAIN:
            skipped["human: can't tell"] += 1
        elif committed_only and machine[item_id][field] == MACHINE_ABSTAINS[field]:
            skipped["tagger abstained"] += 1
        else:
            pairs.append((h, machine[item_id][field]))
    return pairs, dict(skipped)


def modality_units(labels: dict[str, dict[str, Any]], machine: dict[str, dict[str, Any]]) -> list[tuple[frozenset[str], frozenset[str]]]:
    """(human tag set, tagger tag set) per posting where the person answered the question."""
    return [(frozenset(row["modality"]), frozenset(machine[i]["modality"]))
            for i, row in sorted(labels.items()) if isinstance(row.get("modality"), list)]


def _tag_kappa(units: Sequence[tuple[frozenset[str], frozenset[str]]]) -> float | None:
    tags = sorted(set().union(*[h | m for h, m in units])) if units else []
    return cohen_kappa([("y" if t in h else "n", "y" if t in m else "n") for h, m in units for t in tags])


def score_modality(units: Sequence[tuple[frozenset[str], frozenset[str]]], *, n_boot: int, seed: int) -> dict[str, Any]:
    n = len(units)
    exact = sum(h == m for h, m in units)
    tp = sum(len(h & m) for h, m in units)
    n_h, n_m = sum(len(h) for h, _ in units), sum(len(m) for _, m in units)
    per_tag = {}
    for t in sorted(set().union(*[h | m for h, m in units])) if units else []:
        both = sum(t in h and t in m for h, m in units)
        per_tag[t] = {"human": sum(t in h for h, _ in units), "machine": sum(t in m for _, m in units), "both": both}
    return {"n": n, "exact": exact, "exact_share": exact / n if n else None, "exact_ci95": wilson(exact, n),
            "tags_human": n_h, "tags_machine": n_m, "tags_both": tp,
            "precision": tp / n_m if n_m else None, "precision_ci95": wilson(tp, n_m),
            "recall": tp / n_h if n_h else None, "recall_ci95": wilson(tp, n_h),
            "kappa": _tag_kappa(units), "kappa_ci95": bootstrap_ci(units, _tag_kappa, n_boot=n_boot, seed=seed),
            "per_tag": per_tag}


# ------------------------------------------------------------------------------------
# submissions
# ------------------------------------------------------------------------------------


class BadSubmission(ValueError):
    pass


def read_submission(path: Path, sheet_id: str, ids: set[str]) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BadSubmission(f"{path.name}: not a readable JSON file ({exc})") from exc
    if not isinstance(data, dict) or data.get("schema") != "human-labels/1":
        raise BadSubmission(f"{path.name}: not an export of the labeling page (schema is not human-labels/1)")
    if data.get("project") != PROJECT:
        raise BadSubmission(f"{path.name}: this file belongs to project {data.get('project')!r}, not {PROJECT}")
    if data.get("sheet_id") != sheet_id:
        raise BadSubmission(f"{path.name}: labels are for sheet {data.get('sheet_id')!r}; the current sheet is {sheet_id}")
    if not LABELER_RE.match(str(data.get("labeler", ""))):
        raise BadSubmission(f"{path.name}: labeler id must be 1-16 characters of a-z, 0-9, _ or -")
    labels = data.get("labels")
    if not isinstance(labels, list) or not all(isinstance(r, dict) and "item_id" in r for r in labels):
        raise BadSubmission(f"{path.name}: 'labels' must be a list of objects with an item_id")
    unknown = sorted({r["item_id"] for r in labels} - ids)
    if unknown:
        raise BadSubmission(f"{path.name}: {len(unknown)} item ids are not in the sheet (first: {unknown[0]})")
    return data


def load_labelers(sub_dir: Path, sheet_id: str, ids: set[str]) -> dict[str, dict[str, Any]]:
    """``labeler -> {"labels": {item_id: row}, "files": [...], "last_export": date, "test": bool}``."""
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(sub_dir.glob("*.json")) if sub_dir.exists() else []:
        data = read_submission(path, sheet_id, ids)
        who = out.setdefault(data["labeler"], {"labels": {}, "files": [], "last_export": "",
                                               "test": data["labeler"].startswith("test")})
        who["files"].append(path.name)
        who["last_export"] = max(who["last_export"], str(data.get("exported_at", ""))[:10])
        for row in data["labels"]:
            old = who["labels"].get(row["item_id"])
            if old is None or str(row.get("labeled_at", "")) >= str(old.get("labeled_at", "")):
                who["labels"][row["item_id"]] = row
    return out


# ------------------------------------------------------------------------------------
# scoring and report
# ------------------------------------------------------------------------------------

HEAD = ("n", "agree", "accuracy", "accuracy_ci95", "kappa", "kappa_ci95")


def score_labeler(labels: dict[str, dict[str, Any]], machine: dict[str, dict[str, Any]], titles: dict[str, str],
                  *, n_boot: int, seed: int) -> dict[str, Any]:
    res: dict[str, Any] = {"n_items": len(labels), "fields": {}, "committed": {}}
    for field in SINGLE_FIELDS:
        pairs, skipped = single_pairs(field, labels, machine)
        res["fields"][field] = {**agreement(pairs, n_boot=n_boot, seed=seed), "left_out": skipped}
        pairs, _ = single_pairs(field, labels, machine, committed_only=True)
        k = sum(a == b for a, b in pairs)
        res["committed"][field] = {"n": len(pairs), "agree": k, "accuracy": k / len(pairs) if pairs else None,
                                   "accuracy_ci95": wilson(k, len(pairs))}
    res["fields"]["modality"] = score_modality(modality_units(labels, machine), n_boot=n_boot, seed=seed)
    res["conventions"] = {}
    for name, rx in CONVENTIONS.items():
        rows = [(labels[i]["seniority"], machine[i]["seniority"]) for i in sorted(labels)
                if rx.search(titles.get(i, "")) and labels[i].get("seniority") not in (None, "", ABSTAIN)]
        res["conventions"][name] = {"n": len(rows), "human": dict(sorted(Counter(a for a, _ in rows).items())),
                                    "tagger": dict(sorted(Counter(b for _, b in rows).items()))}
    res["posting_gone"] = sum(bool(r.get("posting_gone")) for r in labels.values())
    res["seen_machine_label"] = sum(bool(r.get("seen_machine_label")) for r in labels.values())
    return res


def inter_annotator(a: dict[str, dict[str, Any]], b: dict[str, dict[str, Any]], *, n_boot: int, seed: int) -> dict[str, Any]:
    """Agreement between two labelers on the postings both labelled."""
    out: dict[str, Any] = {}
    both = sorted(set(a) & set(b))
    for field in SINGLE_FIELDS:
        pairs = [(a[i][field], b[i][field]) for i in both
                 if a[i].get(field) and b[i].get(field) and ABSTAIN not in (a[i][field], b[i][field])]
        r = agreement(pairs, n_boot=n_boot, seed=seed)
        out[field] = {k: r[k] for k in HEAD}
    units = [(frozenset(a[i]["modality"]), frozenset(b[i]["modality"])) for i in both
             if isinstance(a[i].get("modality"), list) and isinstance(b[i].get("modality"), list)]
    m = score_modality(units, n_boot=n_boot, seed=seed)
    out["modality"] = {"n": m["n"], "agree": m["exact"], "accuracy": m["exact_share"], "accuracy_ci95": m["exact_ci95"],
                       "kappa": m["kappa"], "kappa_ci95": m["kappa_ci95"]}
    return out


def _f(x: float | None, digits: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


def _ci(ci: Sequence[float] | None) -> str:
    return "n/a" if ci is None else f"{ci[0]:.2f} to {ci[1]:.2f}"


def _line(r: dict[str, Any]) -> str:
    if not r["n"]:
        return "no scorable answer yet"
    return (f"{r['agree']}/{r['n']} agree = {_f(r['accuracy'])} (Wilson 95% {_ci(r['accuracy_ci95'])}); "
            f"Cohen's kappa {_f(r['kappa'])} (bootstrap 95% {_ci(r['kappa_ci95'])})")


def _confusion_md(r: dict[str, Any]) -> list[str]:
    cols = sorted({b for row in r["confusion"].values() for b in row})
    lines = ["| human \\ tagger | " + " | ".join(cols) + " | total |", "|---|" + "---:|" * (len(cols) + 1)]
    for a, row in r["confusion"].items():
        lines.append(f"| **{a}** | " + " | ".join(str(row.get(c, "")) for c in cols) + f" | {sum(row.values())} |")
    lines += ["", "| class | human | tagger | both | precision of the tagger | recall of the tagger |",
              "|---|---:|---:|---:|---:|---:|"]
    for c, v in r["per_class"].items():
        lines.append(f"| {c} | {v['human']} | {v['machine']} | {v['both']} | {_f(v['precision'])} | {_f(v['recall'])} |")
    return lines


def _modality_md(m: dict[str, Any]) -> list[str]:
    if not m["n"]:
        return ["No answered posting yet.", ""]
    lines = [f"- Exact tag set: {m['exact']}/{m['n']} postings = {_f(m['exact_share'])} (Wilson 95% {_ci(m['exact_ci95'])})",
             f"- Precision of the tagger, per tag: {m['tags_both']}/{m['tags_machine']} = {_f(m['precision'])} "
             f"(Wilson 95% {_ci(m['precision_ci95'])})",
             f"- Recall of the tagger, per tag: {m['tags_both']}/{m['tags_human']} = {_f(m['recall'])} "
             f"(Wilson 95% {_ci(m['recall_ci95'])})",
             f"- Cohen's kappa over (posting, tag) decisions: {_f(m['kappa'])} (bootstrap 95% {_ci(m['kappa_ci95'])})", ""]
    if m["per_tag"]:
        lines += ["| tag | human | tagger | both |", "|---|---:|---:|---:|"]
        lines += [f"| {t} | {v['human']} | {v['machine']} | {v['both']} |" for t, v in m["per_tag"].items()]
        lines.append("")
    return lines


def build(root: Path, sub_dir: Path, *, n_boot: int = 2000, seed: int = 0) -> tuple[dict[str, Any], str]:
    """Score everything in ``sub_dir``; returns (summary dict, report markdown)."""
    sheet = load_sheet(root)
    ids = sheet["ids"]
    machine = load_machine(root)
    labelers = load_labelers(sub_dir, sheet["sheet_id"], set(ids))
    check = integrity_check(root)
    scored = {w: score_labeler(v["labels"], machine, sheet["title"], n_boot=n_boot, seed=seed)
              for w, v in labelers.items()}
    real = sorted((w for w, v in labelers.items() if not v["test"]), key=lambda w: (-len(labelers[w]["labels"]), w))
    summary: dict[str, Any] = {
        "schema": "human-eval-summary/1", "project": PROJECT, "sheet_id": sheet["sheet_id"], "n_sheet": len(ids),
        "status": "none", "display": "No human labels yet", "labelers": [], "primary": None, "fields": {},
        "inter_annotator": None, "integrity": check,
        "note": "Agreement between a person's blind labels and the tagger's labels frozen at the draw "
                f"(extractor {', '.join(check['extractor_version_at_draw'])}). Stratified sample, not weighted to the "
                "population. Written by scripts/score_human_labels.py; see docs/human_eval/report.md.",
    }
    for w in real:
        summary["labelers"].append({"id": w, "n_labeled": len(labelers[w]["labels"]),
                                    "last_export": labelers[w]["last_export"]})
    ia = None
    if len(real) >= 2:
        ia = inter_annotator(labelers[real[0]]["labels"], labelers[real[1]]["labels"], n_boot=n_boot, seed=seed)
        summary["inter_annotator"] = {"labelers": real[:2], **ia}
    if real:
        w = real[0]
        s, n = scored[w], len(labelers[w]["labels"])
        complete = n == len(ids)
        summary["status"] = "complete" if complete else "partial"
        for field in SINGLE_FIELDS:
            summary["fields"][field] = {k: s["fields"][field][k] for k in HEAD}
        m = s["fields"]["modality"]
        summary["fields"]["modality"] = {k: m[k] for k in ("n", "exact", "exact_share", "exact_ci95", "precision",
                                                           "precision_ci95", "recall", "recall_ci95", "kappa", "kappa_ci95")}
        summary["primary"] = {"labeler": w, "field": PRIMARY_FIELD, **summary["fields"][PRIMARY_FIELD]}
        parts = [f"{FIELD_TITLES[f].lower()} {_f(s['fields'][f]['accuracy'])} ({_ci(s['fields'][f]['accuracy_ci95'])})"
                 for f in SINGLE_FIELDS]
        summary["display"] = (
            f"Human-verified: n={n} of {len(ids)}{'' if complete else ' (interim)'}, labeler {w}, "
            f"exported {labelers[w]['last_export'] or 'date unknown'}. Agreement with the tagger (95% CI): "
            + "; ".join(parts) + f"; modality tags, exact set {_f(m['exact_share'])} ({_ci(m['exact_ci95'])})."
            + ("" if check["rules_unchanged_since_draw"] else " The rules have changed since the draw: these figures "
               "describe extractor " + ", ".join(check["extractor_version_at_draw"]) + "."))

    md = ["# Human labels vs the tagger", "",
          "Generated by `scripts/score_human_labels.py` from the files in `labeling/submissions/`. Do not edit by "
          "hand: it is rewritten whenever a submission is added or removed. How the labels are collected: "
          "[`docs/labeling.md`](../labeling.md).", "", f"**{summary['display']}**", "",
          f"Sheet `{sheet['sheet_id']}`: {len(ids)} postings, stratified by company x function, drawn 2026-12-14 "
          f"(`labeling/manifest.json`). The tagger's labels are those of extractor "
          f"{', '.join(check['extractor_version_at_draw'])} at commit `{check['rules_commit_at_draw'][:7]}`.", "",
          "## Is this still the drawn sheet?", "",
          f"- Sheet file unchanged: **{'yes' if check['sheet_unchanged'] else 'NO'}**",
          f"- Frozen tagger labels unchanged: **{'yes' if check['machine_labels_unchanged'] else 'NO'}**",
          f"- Rule files unchanged since the draw: **{'yes' if check['rules_unchanged_since_draw'] else 'no'}**"
          + ("" if check["rules_unchanged_since_draw"] else " (the figures below describe the rules as they were at the "
             "draw, not the current ones; a changed tagger needs a new sample)"), ""]
    if not labelers:
        md += ["No submission yet. Open the labeling page, label, export, and upload the file to "
               "`labeling/submissions/`.", ""]
    for w in sorted(labelers, key=lambda w: (labelers[w]["test"], -len(labelers[w]["labels"]), w)):
        v, s = labelers[w], scored[w]
        tag = " (TEST FILE, not a human label, not counted)" if v["test"] else ""
        md += [f"## Labeler `{w}`{tag}", "",
               f"{len(v['labels'])} of {len(ids)} postings labelled"
               f"{'' if len(v['labels']) == len(ids) else ' (interim)'}; "
               f"files: {', '.join('`' + f + '`' for f in v['files'])}; last export {v['last_export'] or 'unknown'}. "
               f"Posting gone on {s['posting_gone']}; tagger's labels already seen on {s['seen_machine_label']}.", ""]
        for field in SINGLE_FIELDS:
            r, c = s["fields"][field], s["committed"][field]
            md += [f"### {FIELD_TITLES[field]}", "", f"- All answered postings: {_line(r)}"]
            if c["n"]:
                md.append(f"- Where the tagger committed (not `{MACHINE_ABSTAINS[field]}`): {c['agree']}/{c['n']} = "
                          f"{_f(c['accuracy'])} (Wilson 95% {_ci(c['accuracy_ci95'])})")
            if r["left_out"]:
                md.append("- Left out: " + "; ".join(f"{k}: {n}" for k, n in sorted(r["left_out"].items())))
            md.append("")
            if r["n"]:
                md += [*_confusion_md(r), ""]
        md += [f"### {FIELD_TITLES['modality']}", "", *_modality_md(s["fields"]["modality"])]
        md += ["### The two open conventions (review item X5)", "",
               "Seniority chosen by the labeler and by the tagger for the titles in question. This is the person's "
               "ruling on the convention, not an error count.", ""]
        for name, c in s["conventions"].items():
            fmt = lambda d: ", ".join(f"{k} {n}" for k, n in d.items()) or "none"  # noqa: E731
            md.append(f"- {name}: {c['n']} labelled. Labeler: {fmt(c['human'])}. Tagger: {fmt(c['tagger'])}.")
        md.append("")
    md += ["## Inter-annotator agreement", ""]
    if ia:
        md += [f"Labelers `{real[0]}` and `{real[1]}`, on the postings both labelled.", ""]
        md += [f"- {FIELD_TITLES[f]}{' (exact tag set)' if f == 'modality' else ''}: {_line(ia[f])}" for f in ia]
        md += ["", "Kappa between two people bounds what any tagger can score against either of them.", ""]
    else:
        md += ["Needs two labelers (ids not starting with `test`) with overlapping postings.", ""]
    md += ["## How to read this", "",
           "- Agreement is not accuracy against truth: the reference is one person's reading of the live posting.",
           "- 100 postings give wide intervals, and the rarer classes have a handful of cases each.",
           "- The sample over-represents small companies and small function families on purpose; pooled figures are "
           "not population figures.",
           "- English and Chinese postings only; the 15% in other languages are not covered.",
           "- No per-posting comparison is published here on purpose (it would unblind a second labeler).", ""]
    return summary, "\n".join(md)


def _round(obj: Any) -> Any:
    if isinstance(obj, float):
        return round(obj, 4)
    if isinstance(obj, dict):
        return {k: _round(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_round(v) for v in obj]
    return obj


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT, help="repository root")
    ap.add_argument("--submissions", type=Path, default=None, help="default: <root>/labeling/submissions")
    ap.add_argument("--out", type=Path, default=None, help="default: <root>/docs/human_eval")
    ap.add_argument("--n-boot", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    sub = a.submissions or a.root / "labeling" / "submissions"
    out = a.out or a.root / "docs" / "human_eval"
    try:
        summary, report = build(a.root, sub, n_boot=a.n_boot, seed=a.seed)
    except BadSubmission as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(_round(summary), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "report.md").write_text(report, encoding="utf-8")
    print(summary["display"])
    print(f"wrote {out / 'report.md'} and {out / 'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
