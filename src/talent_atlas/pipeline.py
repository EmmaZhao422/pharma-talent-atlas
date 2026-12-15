"""Pipeline stages: snapshots -> normalised tables -> lifecycle -> extraction -> analytics.

Every stage reads files and writes files under ``data/derived`` (plus the durable
``data/features`` shards). Stages are idempotent and deterministic: the same snapshots
always produce byte-identical Parquet tables, so nothing derived needs to be committed.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd

from talent_atlas.analytics import (
    coverage_bias,
    detection,
    flows,
    geography,
    shifts,
    similarity,
    survival,
)
from talent_atlas.config import Paths
from talent_atlas.lifecycle.engine import CrawlDay, LifecycleConfig, build_lifecycle
from talent_atlas.lifecycle.reposts import assign_lineages, detect_reposts, duplicate_groups
from talent_atlas.models import CrawlStatus
from talent_atlas.storage.snapshots import FeatureStore, SnapshotStore

log = logging.getLogger(__name__)

MIN_GROUP_FOR_SURVIVAL = 20
# A Kaplan-Meier step computed from a handful of postings at risk is noise with a decimal
# point. On the third crawl day the first version published "median 8 days" for a company
# from 7 closures among the 6 postings that happened to be 8 days old (review round 2).
# Curve points, medians and S(t) are reported only where at least this many postings are at
# risk, and a group needs this many observed closures to be listed at all.
MIN_AT_RISK_FOR_SURVIVAL = 20
MIN_EVENTS_FOR_SURVIVAL = 10
MIN_DAYS_FOR_LOGRANK = 28  # observation span (days) before group comparisons are tested


# ---------------------------------------------------------------------- I/O helpers
def write_table(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)


def read_table(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path)


def write_json(obj: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")


def load_postings(paths: Paths) -> pd.DataFrame:
    """Lifecycle postings with ``locations`` decoded from JSON and features merged if present."""
    df = read_table(paths.derived / "postings.parquet")
    df["locations"] = [json.loads(s) if s else [] for s in df["locations_json"]]
    return df


# ---------------------------------------------------------------------- stages
def stage_normalize(paths: Paths) -> dict[str, pd.DataFrame]:
    """Snapshots -> ``crawl_health`` and ``observations`` tables."""
    store = SnapshotStore(paths.data_dir)
    health_rows = [h.model_dump(mode="json") for h in store.iter_health()]
    for row in health_rows:
        row["notes"] = " | ".join(row["notes"])
    health = pd.DataFrame(health_rows)
    obs_rows: list[dict[str, Any]] = []
    for date in store.dates():
        for company in store.companies_on(date):
            for r in store.read_rows(date, company):
                obs_rows.append(
                    {
                        "crawl_date": date,
                        "company": company,
                        "ats": r["ats"],
                        "posting_key": r["posting_key"],
                        "content_hash": r["content_hash"],
                        "description_hash": r.get("description_hash"),
                    }
                )
    obs = pd.DataFrame(
        obs_rows,
        columns=["crawl_date", "company", "ats", "posting_key", "content_hash", "description_hash"],
    )
    write_table(health, paths.derived / "crawl_health.parquet")
    write_table(obs, paths.derived / "observations.parquet")
    log.info("normalize: %d company-days, %d observations", len(health), len(obs))
    return {"crawl_health": health, "observations": obs}


def load_crawl_days(store: SnapshotStore) -> list[CrawlDay]:
    days = []
    for health in store.iter_health():
        rows = (
            store.read_rows(health.crawl_date, health.company)
            if health.status in (CrawlStatus.COMPLETE, CrawlStatus.PARTIAL)
            else []
        )
        days.append(CrawlDay(health.crawl_date, health.company, health.ats, health.status, rows))
    return days


def stage_lifecycle(paths: Paths, close_after: int = 2) -> dict[str, pd.DataFrame]:
    """Snapshots -> postings (SCD), versions, spells, streams, reposts."""
    store = SnapshotStore(paths.data_dir)
    crawl_days = load_crawl_days(store)
    result = build_lifecycle(crawl_days, LifecycleConfig(close_after=close_after))
    # Reposts are linked through description sketches stored with the features (text is not
    # in the repository); a description without a stored sketch falls back to its text.
    features = FeatureStore(paths.data_dir / "features")
    sketches: dict[str, str] = {}
    needed = {p["description_hash"] for p in result.postings if p.get("description_hash")}
    for company in sorted({p["company"] for p in result.postings}):
        for h, row in features.load(company).items():
            if row.get("sketch"):
                sketches[h] = row["sketch"]
    descriptions: dict[str, str] = {}
    if needed - set(sketches):
        for company in store.descriptions.companies():
            for h, text in store.descriptions.load(company).items():
                if h not in sketches:
                    descriptions[h] = text
    links = detect_reposts(result.postings, descriptions, sketches=sketches)
    link_by_key = {link["posting_key"]: link for link in links}
    lineage = assign_lineages([p["posting_key"] for p in result.postings], links)
    dupes = duplicate_groups(result.postings)
    for p in result.postings:
        link = link_by_key.get(p["posting_key"])
        p["repost_of"] = link["repost_of"] if link else None
        p["repost_similarity"] = link["similarity"] if link else None
        p["lineage_id"] = lineage[p["posting_key"]]
        p["duplicate_group"] = dupes.get(p["posting_key"])
        p["locations_json"] = json.dumps(p.pop("locations"), ensure_ascii=False, sort_keys=True)
    # How far can "absent from a complete crawl" be trusted, per route? (analytics/detection.py)
    detect = detection.detection_by_stream(crawl_days, close_after=close_after)
    unstable = {
        (r.company, r.ats) for r in detect.itertuples(index=False) if r.unstable_listing
    }
    flags = detection.closure_flags(result.postings, {link["repost_of"] for link in links}, unstable)
    for p in result.postings:
        p["closure_flag"] = flags.get(p["posting_key"])
    tables = {
        "detection": detect,
        "closure_sensitivity": detection.closure_sensitivity(
            crawl_days, config=LifecycleConfig(close_after=close_after)
        ),
        "postings": pd.DataFrame(result.postings),
        "versions": pd.DataFrame(result.versions),
        "spells": pd.DataFrame(result.spells),
        "streams": pd.DataFrame(result.streams),
        "reposts": pd.DataFrame(links, columns=["posting_key", "repost_of", "similarity", "method"]),
    }
    for name, df in tables.items():
        write_table(df, paths.derived / f"{name}.parquet")
    log.info(
        "lifecycle: %d postings, %d versions, %d repost links",
        len(tables["postings"]), len(tables["versions"]), len(links),
    )
    return tables


def stage_extract(paths: Paths) -> dict[str, Any]:
    """Descriptions -> features, ontology hits, distinctive terms, topics."""
    from talent_atlas.extract.pipeline import run_extraction

    store = SnapshotStore(paths.data_dir)
    postings = read_table(paths.derived / "postings.parquet")
    dates = store.dates()
    as_of = dates[-1] if dates else dt.date.today()
    out = run_extraction(
        postings, store.descriptions, FeatureStore(paths.data_dir / "features"), as_of
    )
    for name in ("features", "ontology_hits", "distinctive_terms", "topics"):
        write_table(out[name], paths.derived / f"{name}.parquet")
    write_json(out["classifier_eval"], paths.derived / "classifier_eval.json")
    log.info("extract: %d feature rows, %d ontology hits", len(out["features"]), len(out["ontology_hits"]))
    return out


def _survival_tables(post: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Kaplan-Meier curves by company and by function, plus log-rank tests."""
    usable = post[post["origin_known"] & post["exit_days"].notna() & (post["exit_days"] > post["entry_days"])]
    curve_rows: list[dict[str, Any]] = []
    summary_rows: list[dict[str, Any]] = []
    tests: dict[str, Any] = {
        "n_postings": len(post),
        "n_usable": len(usable),
        "n_excluded_unknown_origin": int((~post["origin_known"]).sum()),
    }
    seen = pd.to_datetime(pd.concat([post["first_seen"], post["last_seen"]]), errors="coerce")
    span_days = int((seen.max() - seen.min()).days) + 1 if len(post) and seen.notna().any() else 0
    tests["observation_days"] = span_days
    tests["min_at_risk"] = MIN_AT_RISK_FOR_SURVIVAL
    tests["min_events"] = MIN_EVENTS_FOR_SURVIVAL

    def add(group_type: str, name: str, df: pd.DataFrame) -> None:
        km = survival.kaplan_meier(df["exit_days"], df["event"], df["entry_days"])
        # trusted region: event times up to the first one with too few postings at risk
        trusted = 0
        for i in range(len(km.times)):
            if int(km.n_at_risk[i]) < MIN_AT_RISK_FOR_SURVIVAL:
                break
            trusted = i + 1
        horizon = float(km.times[trusted - 1]) if trusted else None

        def within(value: float | None) -> float | None:
            ok = value is not None and horizon is not None and value <= horizon
            return value if ok else None

        def s_at(t: float) -> float | None:
            return round(km.survival_at(t), 4) if horizon is not None and t <= horizon else None

        summary_rows.append(
            {
                "group_type": group_type, "group": name, "n": km.n_subjects,
                "events": km.n_events_total,
                "left_truncated": int((df["entry_days"] > 0).sum()),
                "median_days": within(km.median()), "q25_days": within(km.quantile(0.25)),
                "s30": s_at(30), "s60": s_at(60), "s90": s_at(90),
                "trusted_through_days": horizon,
            }
        )
        for i, t in enumerate(km.times[:trusted]):
            curve_rows.append(
                {
                    "group_type": group_type, "group": name, "t": float(t),
                    "n_at_risk": int(km.n_at_risk[i]), "n_events": int(km.n_events[i]),
                    "survival": round(float(km.survival[i]), 5),
                    "ci_low": round(float(km.ci_low[i]), 5),
                    "ci_high": round(float(km.ci_high[i]), 5),
                }
            )

    if not usable.empty:
        add("all", "(all)", usable)
    for group_type, column in (("company", "company"), ("function", "function"), ("seniority", "seniority")):
        if column not in usable.columns or usable.empty:
            continue
        groups = [
            g for g, df in usable.groupby(column)
            if len(df) >= MIN_GROUP_FOR_SURVIVAL and int(df["event"].sum()) >= MIN_EVENTS_FOR_SURVIVAL
        ]
        for g in sorted(groups):
            add(group_type, str(g), usable[usable[column] == g])
        sub = usable[usable[column].isin(groups)]
        if len(groups) >= 2 and sub["event"].sum() >= 5 and span_days >= MIN_DAYS_FOR_LOGRANK:
            lr = survival.logrank_test(sub["exit_days"], sub["event"], sub[column].astype(str), sub["entry_days"])
            tests[f"logrank_{group_type}"] = {
                "statistic": round(lr.statistic, 4), "dof": lr.dof, "p_value": lr.p_value,
                "groups": len(groups),
            }
    curves = pd.DataFrame(
        curve_rows,
        columns=["group_type", "group", "t", "n_at_risk", "n_events", "survival", "ci_low", "ci_high"],
    )
    summary = pd.DataFrame(
        summary_rows,
        columns=["group_type", "group", "n", "events", "left_truncated", "median_days", "q25_days",
                 "s30", "s60", "s90", "trusted_through_days"],
    )
    return curves, summary, tests


def _shift_windows(post: pd.DataFrame) -> dict[str, int]:
    """Recent/baseline windows for shift alerts: 28 vs 84 days once 16 weeks of history
    exist; with a shorter history, the last third vs the first two thirds (min 7 days)."""
    new = post[~post["left_truncated"].astype(bool)]
    if new.empty:
        return {}
    first = pd.to_datetime(new["first_seen"])
    span = int((first.max() - first.min()).days) + 1
    if span >= 112:
        return {"recent_days": 28, "baseline_days": 84}
    recent = max(7, span // 3)
    return {"recent_days": recent, "baseline_days": max(7, span - recent)}


_BIAS_MODALITIES = ("monoclonal_antibody", "vaccine", "cell_therapy", "adc", "radiopharmaceutical")


def _coverage_bias_tables(
    paths: Paths, post: pd.DataFrame, hits: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Who is missing from the registry's companies, and what that could do to headline
    shares (see analytics/coverage_bias.py). Empty tables if the registry is unavailable or
    none of its companies has data (the offline demo)."""
    strata_cols = ["stratum", "companies", "covered", "missing", "coverage", "open_postings", "weight"]
    bias_cols = ["statistic", "postings", "observed", "poststratified", "strata_without_data",
                 "missing_mass", "bound_low", "bound_high", "bound_low_half_m", "bound_high_half_m",
                 "bound_low_double_m", "bound_high_double_m", "loo_min", "loo_max"]
    empty = pd.DataFrame(columns=strata_cols), pd.DataFrame(columns=bias_cols)
    try:
        from talent_atlas.registry import load_registry

        registry = load_registry(paths.registry)
    except (FileNotFoundError, ValueError):
        return empty
    open_post = post[post["status"] == "open"]
    slugs = set(registry.slugs())
    open_post = open_post[open_post["company"].isin(slugs)]
    if open_post.empty:
        return empty
    rows = [{"slug": c.slug, "rank": c.rank, "hq_country": c.hq_country} for c in registry.companies]
    companies = coverage_bias.company_frame(rows, open_post.groupby("company").size().to_dict())
    indicators: dict[str, Any] = {
        "R&D functions (research, clinical development, data/computational)": lambda p: p["is_rd"].fillna(False),
        "function: research": lambda p: p["function"] == "research",
        "function: commercial": lambda p: p["function"] == "commercial",
        "function: manufacturing / CMC": lambda p: p["function"] == "cmc_manufacturing",
    }
    mod = hits[hits["facet"] == "modality"]
    for concept in _BIAS_MODALITIES:
        keys = set(mod.loc[mod["concept_id"] == concept, "posting_key"])
        indicators[f"modality: {concept}"] = lambda p, keys=keys: p["posting_key"].isin(keys)
    strata = coverage_bias.coverage_by_stratum(companies)
    bias = coverage_bias.bias_report(companies, open_post.reset_index(drop=True), indicators)
    return strata[strata_cols], bias[bias_cols]


def stage_analyze(paths: Paths) -> dict[str, pd.DataFrame]:
    """Lifecycle + features -> analytics tables and the DuckDB database."""
    post = load_postings(paths)
    feats = read_table(paths.derived / "features.parquet")
    hits = read_table(paths.derived / "ontology_hits.parquet")
    streams = read_table(paths.derived / "streams.parquet")
    post = post.merge(feats.drop(columns=["company"]), on="posting_key", how="left")
    # analytics use the company's currently active route only (no double counting)
    active = streams[streams["active_route"]][["company", "ats"]]
    post = post.merge(active.assign(_active=True), on=["company", "ats"], how="left")
    post = post[post["_active"].fillna(False).astype(bool)].drop(columns="_active")

    last_crawl = pd.to_datetime(streams["last_crawl"]).max() if len(streams) else None
    end = last_crawl.date() if last_crawl is not None and not pd.isna(last_crawl) else None
    tables: dict[str, pd.DataFrame] = {}
    tables["stock_flow_daily"] = flows.daily_stock_flow(post, end)
    tables["turnover"] = flows.turnover_summary(tables["stock_flow_daily"])
    vel = flows.weekly_velocity(post, ["company", "function"])
    clo = flows.weekly_closures(post, ["company", "function"])
    tables["velocity_weekly"] = vel.merge(clo, on=["week", "company", "function"], how="outer").fillna(
        {"new_postings": 0, "closed_postings": 0}
    ).astype({"new_postings": int, "closed_postings": int}).sort_values(
        ["week", "company", "function"]
    ).reset_index(drop=True)
    curves, summary, tests = _survival_tables(post)
    tables["survival_curves"], tables["survival_summary"] = curves, summary
    hubs, sites = geography.hub_concentration(post[post["status"] == "open"])
    tables["hubs_summary"], tables["hub_sites"] = hubs, sites
    demand = [shifts.demand_index(post, hits, facet).assign(facet=facet) for facet in ("modality", "skill", "therapeutic_area")]
    tables["demand_index"] = pd.concat(demand, ignore_index=True)
    tables["shift_alerts"] = shifts.shift_alerts(post, hits, **_shift_windows(post))
    matrix = similarity.company_concept_matrix(post, hits)
    sim = similarity.tfidf_cosine(matrix)
    tables["company_similarity"] = similarity.nearest_companies(sim, k=5) if len(sim) > 1 else pd.DataFrame(
        columns=["company", "rank", "other", "similarity"]
    )
    # concept prevalence among currently open postings (the "what is being asked for" table)
    open_keys = post[post["status"] == "open"][["posting_key", "company"]]
    n_open = open_keys.groupby("company").size().rename("open_postings")
    prev = (
        hits.merge(open_keys, on="posting_key")
        .groupby(["company", "facet", "concept_id", "label"]).size().rename("postings").reset_index()
    )
    prev = prev.merge(n_open, on="company")
    prev["share"] = (prev["postings"] / prev["open_postings"]).round(4)
    tables["concept_prevalence"] = prev.sort_values(["company", "facet", "postings"], ascending=[True, True, False])
    # "who is hiring for X, and where": open postings per modality, company and site
    open_sites = post[post["status"] == "open"][["posting_key", "company", "city", "country"]]
    mod_sites = hits[hits["facet"] == "modality"].merge(open_sites, on="posting_key")
    mod_sites = mod_sites.assign(
        city=mod_sites["city"].fillna("(unknown)"), country=mod_sites["country"].fillna("(unknown)")
    )
    tables["modality_sites"] = (
        mod_sites.groupby(["concept_id", "label", "company", "country", "city"])
        .agg(postings=("posting_key", "nunique"), in_title=("in_title", "sum"))
        .reset_index()
        .astype({"postings": int, "in_title": int})
        .sort_values(["concept_id", "postings", "company", "country", "city"], ascending=[True, False, True, True, True])
        .reset_index(drop=True)
    )
    tables["coverage_strata"], tables["coverage_bias"] = _coverage_bias_tables(paths, post, hits)
    for name, df in tables.items():
        write_table(df, paths.derived / f"{name}.parquet")
    write_json(tests, paths.derived / "survival_tests.json")
    build_database(paths)
    log.info("analyze: wrote %d tables + %s", len(tables), paths.database)
    return tables


def build_database(paths: Paths) -> Path:
    """Load every derived Parquet table into one DuckDB file (rebuilt from scratch)."""
    import duckdb

    db = paths.database
    if db.exists():
        db.unlink()
    con = duckdb.connect(str(db))
    try:
        for parquet in sorted(paths.derived.glob("*.parquet")):
            con.execute(
                f'CREATE TABLE "{parquet.stem}" AS SELECT * FROM read_parquet(?)', [str(parquet)]
            )
        con.execute(
            """
            CREATE VIEW open_postings AS
            SELECT p.*, f.function, f.seniority, f.is_rd, f.min_degree, f.phd_mentioned
            FROM postings p LEFT JOIN features f USING (posting_key)
            WHERE p.status = 'open'
            """
        )
    finally:
        con.close()
    return db


def stage_build_site(paths: Paths) -> Path:
    from talent_atlas.site.build import build_site

    return build_site(paths)


def run_all(paths: Paths, close_after: int = 2) -> None:
    stage_normalize(paths)
    stage_lifecycle(paths, close_after=close_after)
    stage_extract(paths)
    stage_analyze(paths)
    stage_build_site(paths)


__all__ = [
    "build_database", "load_crawl_days", "load_postings", "run_all", "stage_analyze",
    "stage_build_site", "stage_extract", "stage_lifecycle", "stage_normalize",
]
