"""Scoring of human labels (scripts/score_human_labels.py), the blind sheet and its draw.

Every submission used here is synthetic TEST data built inside the test; none is a
person's label.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

from talent_atlas.extract.classify import FUNCTIONS, SENIORITY
from talent_atlas.site.build import publish_labeling

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


shl = _load("score_human_labels", "scripts/score_human_labels.py")
draw = _load("draw_sheet", "labeling/draw_sheet.py")
SHEET = json.loads((ROOT / "labeling" / "sheet.json").read_text("utf-8"))
MACHINE = json.loads((ROOT / "labeling" / "machine_labels.json").read_text("utf-8"))["labels"]
MANIFEST = json.loads((ROOT / "labeling" / "manifest.json").read_text("utf-8"))
IDS = [i["item_id"] for i in SHEET["items"]]


def test_wilson_and_kappa_hand_computed():
    # Wilson, k=8, n=10: centre = (0.8 + 0.19207)/1.38415 = 0.71672, half = 0.22659
    lo, hi = shl.wilson(8, 10)
    assert lo == pytest.approx(0.4902, abs=5e-4) and hi == pytest.approx(0.9433, abs=5e-4)
    assert shl.wilson(0, 0) is None
    # kappa: 20 yes/yes, 5 yes/no, 10 no/yes, 15 no/no -> p_o 0.7, p_e 0.5, kappa 0.4
    pairs = [("y", "y")] * 20 + [("y", "n")] * 5 + [("n", "y")] * 10 + [("n", "n")] * 15
    assert shl.cohen_kappa(pairs) == pytest.approx(0.4)
    assert shl.cohen_kappa([("a", "a")] * 5) is None
    r = shl.agreement(pairs, n_boot=300, seed=0)
    assert r["kappa_ci95"][0] < 0.4 < r["kappa_ci95"][1] and r["confusion"]["n"] == {"n": 15, "y": 10}


def test_modality_scoring_hand_computed():
    f = frozenset
    units = [(f({"adc"}), f({"adc"})), (f(), f({"vaccine"})), (f({"adc", "peptide"}), f({"adc"})), (f(), f())]
    m = shl.score_modality(units, n_boot=200, seed=0)
    assert (m["exact"], m["tags_both"], m["tags_machine"], m["tags_human"]) == (2, 2, 3, 3)
    assert m["precision"] == pytest.approx(2 / 3) and m["recall"] == pytest.approx(2 / 3)
    # 12 (posting, tag) decisions: 2 yes/yes, 1 yes/no, 1 no/yes, 8 no/no: p_o = 10/12,
    # p_e = (3*3 + 9*9)/144 = 0.625, kappa = (0.8333 - 0.625)/0.375 = 0.5556
    assert m["kappa"] == pytest.approx(0.5556, abs=1e-4)
    assert m["per_tag"]["adc"] == {"human": 2, "machine": 2, "both": 2}


def test_served_sheet_is_blind():
    assert len(IDS) == 100 == len(set(IDS))
    for item in SHEET["items"]:
        assert set(item) == {"item_id", "title", "company", "location", "url"}
        assert item["url"].startswith("https://")
    text = (ROOT / "labeling" / "sheet.json").read_text("utf-8")
    for word in ("function", "seniority", "min_degree", "modality", "description"):
        assert f'"{word}"' not in text


def test_manifest_matches_files_and_strata():
    import hashlib

    sha = lambda n: hashlib.sha256((ROOT / "labeling" / n).read_bytes()).hexdigest()  # noqa: E731
    assert MANIFEST["sheet_sha256"] == sha("sheet.json")
    assert MANIFEST["machine_labels_sha256"] == sha("machine_labels.json")
    assert MANIFEST["seed"] == 20261214 and re.fullmatch(r"[0-9a-f]{40}", MANIFEST["rules_commit_at_draw"])
    assert set(MACHINE) == set(IDS)
    by_fn: dict[str, int] = {}
    for v in MACHINE.values():
        by_fn[v["function"]] = by_fn.get(v["function"], 0) + 1
    assert by_fn == MANIFEST["sample_by_function"] and min(by_fn.values()) >= 2 and len(by_fn) == 13
    assert sum(c["sample"] for c in MANIFEST["cells"]) == 100 and all(c["sample"] <= c["frame"] for c in MANIFEST["cells"])
    assert len(MANIFEST["sample_by_company"]) >= 30  # the companies take turns inside a family


def test_draw_is_reproducible_and_spreads_companies():
    import pandas as pd

    frame = pd.DataFrame({"posting_key": [f"k{i:03d}" for i in range(300)],
                          "company": ["big"] * 240 + ["mid"] * 40 + ["small"] * 20,
                          "function": (["commercial"] * 200 + ["research"] * 40) + ["commercial"] * 40 + ["research"] * 20})
    a, alloc = draw.draw(frame, 30, seed=7)
    b, _ = draw.draw(frame, 30, seed=7)
    assert a == b and len(set(a)) == 30 and alloc == {"commercial": 24, "research": 6}
    companies = frame.set_index("posting_key").loc[a, "company"].value_counts().to_dict()
    assert companies["small"] == 3 and companies["mid"] == 12 and companies["big"] == 15  # turns, not proportional
    assert draw.allocate({"a": 96, "b": 3, "c": 1}, 10) == {"a": 7, "b": 2, "c": 1}  # floor 2, capped by the stratum size


def test_page_options_equal_the_taggers_vocabularies():
    cfg = (ROOT / "labeling" / "app" / "config.js").read_text("utf-8")
    cut = lambda a, b: re.findall(r'\{ v: "([a-z_]+)"', cfg[cfg.index(f'id: "{a}"'):cfg.index(b)])  # noqa: E731
    assert cut("function", 'id: "seniority"') == list(FUNCTIONS)
    assert cut("seniority", 'id: "min_degree"') == [s for s in SENIORITY if s != "unknown"] + ["cant_tell"]
    onto = yaml.safe_load((ROOT / "src/talent_atlas/resources/ontology.yaml").read_text("utf-8"))
    assert cut("modality", "flags:")[:-1] == list(onto["modality"])
    degrees = set(cut("min_degree", 'id: "modality"')) - {"cant_tell"}
    assert {v["min_degree"] for v in MACHINE.values()} <= degrees
    js = (ROOT / "labeling" / "app" / "label.js").read_text("utf-8")
    assert re.findall(r"fetch\(([^,)]+)", js) == ["CFG.sheet", '"human_eval.json"']


def test_publish_hook_never_publishes_machine_labels(tmp_path):
    assert publish_labeling(tmp_path, ROOT)
    names = sorted(p.name for p in (tmp_path / "label").iterdir())
    assert names == ["config.js", "human_eval.json", "index.html", "label.css", "label.js", "sheet.json"]
    assert not publish_labeling(tmp_path / "x", tmp_path)


def test_no_test_or_fake_submission_is_committed():
    for path in (ROOT / "labeling" / "submissions").glob("*.json"):
        data = json.loads(path.read_text("utf-8"))
        assert not str(data.get("labeler", "test")).startswith("test"), f"{path.name} is a test file"
        assert "test" not in path.name and "fake" not in path.name


def _submission(labeler: str, rows: list[dict], when: str = "2026-12-14T10:00:00.000Z") -> dict:
    return {"schema": "human-labels/1", "project": "pharma-talent-atlas", "sheet_id": SHEET["sheet_id"],
            "labeler": labeler, "exported_at": when, "n_items_in_sheet": 100, "n_labeled": len(rows), "labels": rows}


def _rows(ids: list[str], flip_every: int = 0) -> list[dict]:
    """TEST rows that copy the frozen tagger labels, with every ``flip_every``-th function changed."""
    out = []
    for n, i in enumerate(ids):
        m = MACHINE[i]
        fn = m["function"]
        if flip_every and n % flip_every == 0:
            fn = "other" if fn != "other" else "corporate"
        out.append({"item_id": i, "labeled_at": "2026-12-14T09:00:00.000Z", "note": "", "function": fn,
                    "seniority": "cant_tell" if m["seniority"] == "unknown" else m["seniority"],
                    "min_degree": m["min_degree"], "modality": list(m["modality"]), "posting_gone": False,
                    "seen_machine_label": False})
    return out


def test_scoring_flow_with_synthetic_test_submissions(tmp_path):
    sub = tmp_path / "submissions"
    sub.mkdir()
    summary, report = shl.build(ROOT, sub, n_boot=100)
    assert summary["status"] == "none" and summary["display"] == "No human labels yet"
    assert summary["integrity"]["sheet_unchanged"] and summary["integrity"]["machine_labels_unchanged"]

    (sub / "labels_talent-atlas_test-fake_2026-12-14.json").write_text(json.dumps(_submission("test-fake", _rows(IDS[:30]))), "utf-8")
    summary, report = shl.build(ROOT, sub, n_boot=100)
    assert summary["display"] == "No human labels yet" and summary["labelers"] == [] and "TEST FILE" in report

    (sub / "a.json").write_text(json.dumps(_submission("aa", _rows(IDS, flip_every=5))), "utf-8")
    (sub / "b.json").write_text(json.dumps(_submission("bb", _rows(IDS[:40]))), "utf-8")
    summary, report = shl.build(ROOT, sub, n_boot=100)
    assert summary["status"] == "complete"
    assert summary["display"].startswith("Human-verified: n=100 of 100, labeler aa, exported 2026-12-14.")
    fn = summary["fields"]["function"]
    assert (fn["n"], fn["agree"]) == (100, 80) and fn["accuracy_ci95"][0] < 0.8 < fn["accuracy_ci95"][1]
    assert summary["fields"]["modality"]["exact_share"] == 1.0
    n_unknown = sum(v["seniority"] == "unknown" for v in MACHINE.values())
    assert summary["fields"]["seniority"]["n"] == 100 - n_unknown  # "can't tell" is left out, and counted
    ia = summary["inter_annotator"]
    assert ia["labelers"] == ["aa", "bb"] and (ia["function"]["n"], ia["function"]["agree"]) == (40, 32)
    assert "review item X5" in report and "Where the tagger committed" in report
    assert all(i not in report for i in IDS)  # no per-posting comparison is published


def test_bad_submissions_are_rejected_with_a_reason(tmp_path):
    cases = {"wrong project": {**_submission("aa", []), "project": "pharma-event-radar"},
             "wrong sheet": {**_submission("aa", []), "sheet_id": "old"},
             "bad labeler": _submission("Emma Zhao", []),
             "unknown item": _submission("aa", [{"item_id": "nope"}])}
    for name, data in cases.items():
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(data), "utf-8")
        with pytest.raises(shl.BadSubmission):
            shl.read_submission(p, SHEET["sheet_id"], set(IDS))
    (tmp_path / "broken.json").write_text("{", "utf-8")
    assert shl.main(["--submissions", str(tmp_path), "--out", str(tmp_path / "o")]) == 2
