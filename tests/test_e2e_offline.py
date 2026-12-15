"""End-to-end test of ``atlas run-all --offline``: simulated timeline -> every stage -> site."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from talent_atlas.cli import main
from talent_atlas.schema import TABLES

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def demo(tmp_path_factory, monkeypatch_module):
    root = tmp_path_factory.mktemp("demo")
    monkeypatch_module.chdir(REPO)  # the demo reads tests/fixtures and docs/ relative to the repo
    rc = main(["--data-dir", str(root / "data"), "--site-dir", str(root / "site"),
               "run-all", "--offline", "--days", "28", "--seed", "7"])
    assert rc == 0
    return root


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def _json(root: Path, name: str):
    return json.loads((root / "site" / "data" / name).read_text(encoding="utf-8"))


def test_everything_is_labelled_simulated(demo):
    meta = _json(demo, "meta.json")
    assert meta["simulated"] is True and meta["schema_version"] == "1.1"
    health = pd.read_parquet(demo / "data/derived/crawl_health.parquet")
    assert health["simulated"].all() and set(health["runner"]) == {"offline-demo"}
    assert "SIMULATED DEMO DATA" in (demo / "site/index.html").read_text(encoding="utf-8")
    sample = json.loads((demo / "data/snapshots/2026-11-02/demo-alpha.meta.json").read_text())
    assert "SIMULATED_DEMO_DATA" in sample["notes"][0]


def test_real_fixture_postings_flow_through_the_real_adapters(demo):
    post = pd.read_parquet(demo / "data/derived/postings.parquet")
    fixture = post[post["company"].str.startswith("fixture-")]
    assert set(fixture["ats"]) >= {"workday", "eightfold", "greenhouse", "lever", "smartrecruiters",
                                   "jsonld", "phenom", "successfactors"}
    emd = fixture[fixture["company"] == "fixture-phenom"].iloc[0]
    assert emd["title"] == "Process Engineer II" and emd["apply_url"].startswith("https://careers.emdgroup.com/")
    assert fixture["left_truncated"].all()  # present from the first simulated day


def test_lifecycle_handles_the_planted_failures(demo):
    health = pd.read_parquet(demo / "data/derived/crawl_health.parquet")
    assert {"failed", "partial", "gated", "complete"} <= set(health["status"])
    post = pd.read_parquet(demo / "data/derived/postings.parquet")
    alpha = post[post["company"] == "demo-alpha"]
    failed_day = health[(health["company"] == "demo-alpha") & (health["status"] == "failed")]["crawl_date"].iloc[0]
    # nothing was "closed" on the failed day or the day of the partial crawl
    partial_day = health[(health["company"] == "demo-alpha") & (health["status"] == "partial")]["crawl_date"].iloc[0]
    assert not alpha["closed_at"].isin([failed_day, partial_day]).any()
    assert (post["status"] == "closed").sum() > 50 and (post["n_edits"] > 0).any()
    reposts = pd.read_parquet(demo / "data/derived/reposts.parquet")
    assert len(reposts) > 0 and (reposts["similarity"] >= 0.8).all()
    assert post["duplicate_group"].notna().sum() >= 2


def test_extraction_and_analytics_outputs(demo):
    feats = pd.read_parquet(demo / "data/derived/features.parquet")
    assert {"research", "cmc_manufacturing", "commercial"} <= set(feats["function"])
    assert feats["salary_min"].notna().sum() > 50 and feats["min_years"].notna().sum() > 50
    hits = pd.read_parquet(demo / "data/derived/ontology_hits.parquet")
    assert {"modality", "skill", "therapeutic_area"} == set(hits["facet"])
    alerts = pd.read_parquet(demo / "data/derived/shift_alerts.parquet")
    planted = alerts[(alerts["company"] == "demo-beta") & (alerts["concept_id"] == "radiopharmaceutical")]
    assert len(planted) == 1 and planted.iloc[0]["direction"] == "up" and planted.iloc[0]["rate_ratio"] > 3
    surv = pd.read_parquet(demo / "data/derived/survival_summary.parquet")
    # planted: 20 vs 60 day mean durations. With 28 simulated days the medians lie beyond the
    # trusted region (fewer than 20 postings at risk) and are withheld; the lower quartiles are
    # inside it.
    by_fn = surv[surv["group_type"] == "function"].set_index("group")
    assert by_fn.loc["commercial", "q25_days"] < by_fn.loc["data_computational", "q25_days"]
    assert by_fn["median_days"].isna().any() and (surv["events"] >= 10).all()
    assert (by_fn["trusted_through_days"].dropna() > 0).all()
    tests = json.loads((demo / "data/derived/survival_tests.json").read_text())
    assert tests["logrank_function"]["p_value"] < 0.05
    sf = pd.read_parquet(demo / "data/derived/stock_flow_daily.parquet")
    for _, grp in sf.groupby("company"):
        delta = grp["inflow"] + grp["arrivals_truncated"] - grp["outflow"]
        assert (grp["stock"].diff().dropna().to_numpy() == delta.iloc[1:].to_numpy()).all()


def test_duckdb_contains_documented_tables(demo):
    con = duckdb.connect(str(demo / "data/derived/atlas.duckdb"), read_only=True)
    try:
        tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        assert set(TABLES) <= tables and "open_postings" in tables
        n_open = con.execute("SELECT count(*) FROM open_postings").fetchone()[0]
        assert n_open == con.execute("SELECT count(*) FROM postings WHERE status = 'open'").fetchone()[0]
        for table, columns in TABLES.items():
            actual = {r[0] for r in con.execute(f'DESCRIBE "{table}"').fetchall()}
            assert actual == set(columns), f"{table}: data dictionary out of sync: {actual ^ set(columns)}"
    finally:
        con.close()


def test_site_pages_and_data_contract(demo):
    site = demo / "site"
    for page in ("index", "company", "explorer", "survival", "terms", "postings", "downloads", "methodology"):
        html = (site / f"{page}.html").read_text(encoding="utf-8")
        assert "<nav" in html and "assets/app.js" in html
    assert "Kaplan" in (site / "methodology.html").read_text(encoding="utf-8")
    companies = _json(demo, "companies.json")
    assert {"company", "name", "open_postings", "median_days", "hhi", "top_modalities"} <= set(companies[0])
    one = json.loads((site / "data/company/demo-alpha.json").read_text())
    assert {"stock_flow", "velocity", "concepts", "hubs", "similar", "terms", "survival"} <= set(one)
    postings = _json(demo, "postings.json")
    assert postings["columns"][-1] == "apply_url" and len(postings["rows"][0]) == len(postings["columns"])
    assert all("description" not in c for c in postings["columns"])
    explorer = _json(demo, "explorer.json")
    assert {"demand", "velocity", "alerts", "labels", "companies"} <= set(explorer)
    survival = _json(demo, "survival.json")
    assert "function:research" in survival["curves"] and survival["tests"]["n_usable"] > 0
    health = _json(demo, "crawl_health.json")
    assert health["coverage"]["companies"] == 50 and len(health["latest"]) >= 3
    downloads = _json(demo, "downloads.json")
    for d in downloads:
        assert (site / "downloads" / f"{d['name']}.csv").exists()
        assert (site / "downloads" / f"{d['name']}.parquet").exists()
    csv = pd.read_csv(site / "downloads/postings.csv")
    assert "description" not in csv.columns and len(csv) == _json(demo, "meta.json")["counts"]["postings_tracked"]


def test_pipeline_is_idempotent_and_deterministic(demo):
    before = {p.name: p.read_bytes() for p in (demo / "data/derived").glob("*.parquet")}
    features_before = sorted(p.name for p in (demo / "data/features").rglob("*.jsonl.gz"))
    rc = main(["--data-dir", str(demo / "data"), "--site-dir", str(demo / "site"), "run-all"])
    assert rc == 0
    after = {p.name: p.read_bytes() for p in (demo / "data/derived").glob("*.parquet")}
    assert before.keys() == after.keys()
    changed = [name for name in before if before[name] != after[name]]
    assert changed == [], f"non-deterministic tables: {changed}"
    assert features_before == sorted(p.name for p in (demo / "data/features").rglob("*.jsonl.gz"))


def test_extraction_survives_without_description_text(demo, tmp_path):
    """The public repo does not carry description text: the committed features (facts, term
    sets, sketches) must be enough to rebuild EVERY derived table identically.

    The first version of this test compared five feature columns and the number of ontology
    hits. It passed while a text-free build silently lost its distinctive terms, its topics,
    every model-assigned function and its text-based repost links, which is exactly what the
    first site published from CI looked like."""
    import shutil

    clone = tmp_path / "data"
    shutil.copytree(demo / "data", clone, ignore=shutil.ignore_patterns("derived", "descriptions"))
    assert not (clone / "descriptions").exists()
    rc = main(["--data-dir", str(clone), "--site-dir", str(tmp_path / "site"), "run-all"])
    assert rc == 0
    tables = sorted(p.name for p in (demo / "data/derived").glob("*.parquet"))
    assert sorted(p.name for p in (clone / "derived").glob("*.parquet")) == tables
    for name in tables:
        with_text = pd.read_parquet(demo / "data/derived" / name)
        without = pd.read_parquet(clone / "derived" / name)
        pd.testing.assert_frame_equal(with_text, without, obj=name)
    terms = pd.read_parquet(clone / "derived/distinctive_terms.parquet")
    assert len(terms) > 50 and {"company", "function"} == set(terms["group_type"])
    assert terms["delta_lo"].notna().all() and (terms["delta_lo"] <= terms["delta"]).mean() > 0.9
    assert len(pd.read_parquet(clone / "derived/topics.parquet")) > 0
    feats = pd.read_parquet(clone / "derived/features.parquet")
    assert (feats["function_source"] == "model").sum() == (
        pd.read_parquet(demo / "data/derived/features.parquet")["function_source"] == "model"
    ).sum()
    reposts = pd.read_parquet(clone / "derived/reposts.parquet")
    assert len(reposts) > 0 and reposts["method"].str.startswith("text").any()
    # the published JSON is the same too
    a = json.loads((demo / "site/data/terms.json").read_text())["groups"]
    b = json.loads((tmp_path / "site/data/terms.json").read_text())["groups"]
    assert a == b and a



def test_round2_overview_and_flows_files_follow_the_contract(demo):
    ov = _json(demo, "overview.json")
    assert {"open_postings", "function_totals", "modality_totals", "function_mix", "scope"} <= set(ov)
    companies = _json(demo, "companies.json")
    assert sum(c["open_postings"] for c in companies) == ov["open_postings"]
    assert sum(r["postings"] for r in ov["function_totals"]) == ov["open_postings"]
    assert set(ov["function_mix"]) == {c["company"] for c in companies if c["open_postings"]}
    assert {"listed_latest", "pending_close", "thin_descriptions", "unstable_listing"} <= set(companies[0])
    fl = _json(demo, "flows.json")
    assert fl["columns"][:3] == ["company", "date", "status"] and "baseline" in fl["columns"]
    rows = [dict(zip(fl["columns"], r, strict=True)) for r in fl["rows"]]
    first = {}
    for r in rows:
        first.setdefault(r["company"], r)
    assert all(r["baseline"] and r["inflow"] == 0 for r in first.values())
    assert {"closed", "by_flag", "sensitivity", "detection", "pending_close"} <= set(fl["closure"])
    assert sum(fl["closure"]["by_flag"].values()) == fl["closure"]["closed"]
    sens = {(r["close_after"], r["vanish_guard"]): r for r in fl["closure"]["sensitivity"]}
    assert sens[(1, False)]["closed"] >= sens[(2, False)]["closed"] >= sens[(3, False)]["closed"]
    feed = [dict(zip(fl["feed"]["columns"], r, strict=True)) for r in fl["feed"]["rows"]]
    meta = _json(demo, "meta.json")
    assert feed and all(r["first_seen"] <= meta["data_through"] for r in feed)
    assert "description" not in fl["feed"]["columns"]
    ps = _json(demo, "postings.json")
    assert {"region", "min_degree", "flags"} <= set(ps["columns"])
    assert (demo / "site/new.html").exists()
    index = (demo / "site/index.html").read_text(encoding="utf-8")
    assert "new.html" in index
