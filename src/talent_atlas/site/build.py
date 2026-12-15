"""Build the static dashboard: JSON data files (the contract in docs/data_contract.md),
CSV/Parquet downloads and the HTML/JS shell. No server; everything is plain files."""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import shutil
from importlib import resources
from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Environment, FileSystemLoader, select_autoescape

from talent_atlas import __version__
from talent_atlas.config import Paths
from talent_atlas.site.minimd import render as render_markdown

log = logging.getLogger(__name__)
SCHEMA_VERSION = "1.1"
PAGES = [
    ("index.html", "Overview"),
    ("company.html", "Companies"),
    ("new.html", "New and closed"),
    ("explorer.html", "Explorer"),
    ("survival.html", "Durations"),
    ("terms.html", "Distinctive terms"),
    ("postings.html", "Postings"),
    ("downloads.html", "Downloads"),
    ("methodology.html", "Methodology"),
]
MAX_POSTINGS_IN_TABLE = 40000
NEW_FEED_DAYS = 7  # the feed of new postings goes this many days back from the latest crawl
THIN_DESCRIPTION_CHARS = 1500  # median description length below this = "teaser" source


def _clean(value: Any) -> Any:
    """Make a value JSON-safe: NaN/NaT -> None, numpy scalars -> Python, dates -> ISO."""
    if value is None:
        return None
    if isinstance(value, float):
        return None if math.isnan(value) or math.isinf(value) else value
    if isinstance(value, dt.datetime | dt.date | pd.Timestamp):
        return None if pd.isna(value) else str(value)[:10]
    if hasattr(value, "item"):
        return _clean(value.item())
    if value is pd.NaT:
        return None
    return value


def records(df: pd.DataFrame, columns: list[str] | None = None) -> list[dict[str, Any]]:
    cols = columns or list(df.columns)
    return [{c: _clean(v) for c, v in zip(cols, row, strict=True)} for row in df[cols].itertuples(index=False)]


def _sanitize(obj: Any) -> Any:
    """Recursively make an object strict-JSON safe (no NaN / Infinity / numpy scalars)."""
    if isinstance(obj, dict):
        return {str(k): _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_sanitize(v) for v in obj]
    return _clean(obj)


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(
        _sanitize(obj), ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False
    )
    path.write_text(text, encoding="utf-8")


def _read(paths: Paths, name: str) -> pd.DataFrame:
    return pd.read_parquet(paths.derived / f"{name}.parquet")


def _read_optional(paths: Paths, name: str) -> pd.DataFrame:
    path = paths.derived / f"{name}.parquet"
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()


def _registry_names(paths: Paths) -> tuple[dict[str, str], dict[str, Any], list[dict[str, Any]]]:
    """Company display names + coverage summary from the registry (if present)."""
    try:
        from talent_atlas.registry import load_registry

        reg = load_registry(paths.registry)
    except (FileNotFoundError, ValueError):
        return {}, {}, []
    names = {c.slug: c.name for c in reg.companies}
    rows = []
    for c in reg.companies:
        route = c.crawl_route()
        rows.append(
            {
                "company": c.slug, "name": c.name, "rank": c.rank, "coverage": c.coverage,
                "route": route.ats if route else None,
                "routes": [{"ats": r.ats, "status": r.status.value, "evidence": r.evidence} for r in c.routes],
            }
        )
    return names, reg.coverage_summary(), rows


def build_data(paths: Paths, out: Path) -> dict[str, Any]:
    """Write every JSON data file. Returns the ``meta`` object."""
    data = out / "data"
    post = _read(paths, "postings")
    feats = _read(paths, "features")
    hits = _read(paths, "ontology_hits")
    health = _read(paths, "crawl_health")
    streams = _read(paths, "streams")
    names, coverage, registry_rows = _registry_names(paths)
    post = post.merge(feats.drop(columns=["company"]), on="posting_key", how="left")
    active = streams[streams["active_route"]][["company", "ats"]].assign(_a=True)
    post = post.merge(active, on=["company", "ats"], how="left")
    post = post[post["_a"].fillna(False).astype(bool)].drop(columns="_a")
    for col, default in (("segment", "pharma"), ("is_evergreen", False), ("closure_flag", None),
                         ("n_returns", 0), ("evergreen_reason", None)):
        if col not in post.columns:
            post[col] = default
    post["is_evergreen"] = post["is_evergreen"].fillna(False).astype(bool)
    post["segment"] = post["segment"].fillna("pharma")
    # "listed" = present in the company's latest informative crawl. An open posting that is
    # not listed is missing from that crawl and waits for confirmation (or sits in a capped
    # or gated listing): it is still "open" by the closure rule, but nobody saw it today.
    last_by_company = pd.to_datetime(post["last_seen"]).groupby(post["company"]).transform("max")
    post["listed"] = (pd.to_datetime(post["last_seen"]) == last_by_company) & (post["status"] == "open")
    detect = _read_optional(paths, "detection")
    sens = _read_optional(paths, "closure_sensitivity")
    simulated = bool(health["simulated"].any()) if len(health) else False
    data_through = _clean(pd.to_datetime(health["crawl_date"]).max()) if len(health) else None
    companies = sorted(post["company"].unique())

    def name_of(slug: str) -> str:
        return names.get(slug, slug)

    # ---- crawl health -----------------------------------------------------------
    health = health.sort_values(["company", "crawl_date"])
    latest = health.groupby("company").tail(1)
    hist = (
        health.groupby(["company", "status"]).size().unstack(fill_value=0).reset_index()
        if len(health) else pd.DataFrame(columns=["company"])
    )
    hist_map = {r["company"]: {k: int(v) for k, v in r.items() if k != "company"} for r in hist.to_dict("records")}
    health_rows = []
    for r in records(latest, ["company", "ats", "crawl_date", "status", "gated", "reported_total", "fetched",
                              "completeness", "details_fetched", "details_pending", "requests", "runner", "notes"]):
        r["name"] = name_of(r["company"])
        r["days_by_status"] = hist_map.get(r["company"], {})
        health_rows.append(r)
    daily = health.groupby(["crawl_date", "status"]).size().unstack(fill_value=0)
    _write_json(data / "crawl_health.json", {
        "latest": health_rows,
        "daily": [{"date": _clean(d), **{k: int(v) for k, v in row.items()}} for d, row in daily.iterrows()],
        "registry": registry_rows,
        "coverage": coverage,
    })

    # ---- per-company summaries -----------------------------------------------------
    stock = _read(paths, "stock_flow_daily")
    hubs = _read(paths, "hubs_summary")
    hub_sites = _read(paths, "hub_sites")
    surv_sum = _read(paths, "survival_summary")
    surv_curves = _read(paths, "survival_curves")
    velocity = _read(paths, "velocity_weekly")
    prevalence = _read(paths, "concept_prevalence")
    sim = _read(paths, "company_similarity")
    terms = _read(paths, "distinctive_terms")
    turnover = _read(paths, "turnover")
    demand = _read(paths, "demand_index")
    alerts = _read(paths, "shift_alerts")
    topics = _read(paths, "topics")

    med = surv_sum[surv_sum["group_type"] == "company"].set_index("group")["median_days"].to_dict()
    hub_map = hubs.set_index("company").to_dict("index") if len(hubs) else {}
    turn_map = turnover.set_index("company").to_dict("index") if len(turnover) else {}
    summary_rows = []
    for c in companies:
        p = post[post["company"] == c]
        open_p = p[p["status"] == "open"]
        new = p[~p["left_truncated"].astype(bool)]
        last = pd.to_datetime(p["last_seen"]).max()
        recent = new[pd.to_datetime(new["first_seen"]) > last - pd.Timedelta(days=28)]
        top_mod = (
            prevalence[(prevalence["company"] == c) & (prevalence["facet"] == "modality")]
            .sort_values("postings", ascending=False).head(3)["label"].tolist()
        )
        described = open_p[open_p["has_description"].fillna(False).astype(bool)]
        med_chars = _clean(described["text_chars"].median()) if len(described) else None
        det_c = detect[detect["company"] == c] if len(detect) else detect
        summary_rows.append({
            "listed_latest": int(open_p["listed"].sum()),
            "pending_close": int(open_p["pending_close"].fillna(False).astype(bool).sum()),
            "non_pharma_open": int((open_p["segment"] == "non_pharma").sum()),
            "unclear_segment_open": int((open_p["segment"] == "unclear").sum()),
            "evergreen_open": int(open_p["is_evergreen"].sum()),
            "closed_flagged": int(((p["status"] == "closed") & p["closure_flag"].notna() & (p["closure_flag"] != "none")).sum()),
            "desc_median_chars": med_chars,
            "thin_descriptions": bool(med_chars is not None and med_chars < THIN_DESCRIPTION_CHARS),
            "unstable_listing": bool(len(det_c) and det_c["unstable_listing"].any()),
            "returns": int(p["n_returns"].fillna(0).sum()),
            "company": c, "name": name_of(c), "open_postings": len(open_p),
            "rd_open": int(open_p["is_rd"].fillna(False).sum()) if "is_rd" in open_p else 0,
            "with_description": int(open_p["has_description"].fillna(False).sum()),
            "tracked_total": len(p), "closed_total": int((p["status"] == "closed").sum()),
            "new_28d": len(recent), "median_days": _clean(med.get(c)),
            "hhi": _clean((hub_map.get(c) or {}).get("hhi")),
            "top_site": (hub_map.get(c) or {}).get("top_site"),
            "implied_duration_days": _clean((turn_map.get(c) or {}).get("implied_duration_days")),
            "top_modalities": top_mod, "first_crawl": _clean(pd.to_datetime(p["first_seen"]).min()),
            "last_crawl": _clean(last),
        })
        vel_c = velocity[velocity["company"] == c]
        _write_json(data / "company" / f"{c}.json", {
            "company": c, "name": name_of(c),
            "stock_flow": records(stock[stock["company"] == c], [
                "date", "stock", "inflow", "outflow", "arrivals_truncated", "inflow_reposts",
                "inflow_older_posted_date", "outflow_flagged", "baseline"]),
            "velocity": records(vel_c, ["week", "function", "new_postings", "closed_postings"]),
            "function_mix": records(
                open_p.groupby("function").size().rename("postings").reset_index().sort_values("postings", ascending=False)),
            "seniority_mix": records(
                open_p.groupby("seniority").size().rename("postings").reset_index().sort_values("postings", ascending=False)),
            "concepts": records(prevalence[prevalence["company"] == c], ["facet", "concept_id", "label", "postings", "share"]),
            "hubs": records(hub_sites[hub_sites["company"] == c], ["site", "country", "postings", "share"]),
            "hub_summary": {k: _clean(v) for k, v in (hub_map.get(c) or {}).items()},
            "similar": [{**r, "other_name": name_of(r["other"])} for r in records(sim[sim["company"] == c], ["rank", "other", "similarity"])],
            "terms": records(terms[(terms["group_type"] == "company") & (terms["group"] == c)], ["rank", "term", "z", "count_group", "count_rest"]),
            "survival": records(surv_curves[(surv_curves["group_type"] == "company") & (surv_curves["group"] == c)],
                                ["t", "survival", "ci_low", "ci_high", "n_at_risk"]),
        })
    _write_json(data / "companies.json", summary_rows)

    # ---- overview: everything the first page needs, in one file -------------------------
    open_all = post[post["status"] == "open"]
    fmix = open_all.groupby(["company", "function"]).size().rename("postings").reset_index()
    mod_open = hits[hits["facet"] == "modality"].merge(open_all[["posting_key"]], on="posting_key")
    mod_tot = (
        mod_open.groupby(["concept_id", "label"])["posting_key"].nunique().rename("postings")
        .reset_index().sort_values(["postings", "concept_id"], ascending=[False, True])
    )
    _write_json(data / "overview.json", {
        "open_postings": len(open_all),
        "function_totals": records(
            open_all.groupby("function").size().rename("postings").reset_index()
            .sort_values(["postings", "function"], ascending=[False, True])),
        "modality_totals": records(mod_tot),
        "function_mix": {
            c: {r["function"]: r["postings"] for r in records(g, ["function", "postings"])}
            for c, g in fmix.groupby("company")
        },
        "scope": {
            "segment": {k: int(v) for k, v in open_all["segment"].value_counts().items()},
            "evergreen": int(open_all["is_evergreen"].sum()),
            "listed": int(open_all["listed"].sum()),
            "pending_close": int(open_all["pending_close"].fillna(False).astype(bool).sum()),
        },
    })

    # ---- flows: daily inflow / outflow, the closure audit and the feed of new postings ----
    hstat = health[["company", "crawl_date", "status", "fetched", "runner"]].copy()
    hstat["date"] = pd.to_datetime(hstat["crawl_date"]).dt.date
    flow = stock.copy()
    flow["date"] = pd.to_datetime(flow["date"]).dt.date
    flow = flow.merge(hstat[["company", "date", "status", "fetched", "runner"]], on=["company", "date"], how="left")
    flow_cols = ["company", "date", "status", "runner", "fetched", "stock", "inflow", "inflow_reposts",
                 "inflow_older_posted_date", "outflow", "outflow_flagged", "arrivals_truncated",
                 "dropped", "baseline"]
    for col in flow_cols:
        if col not in flow.columns:
            flow[col] = None
    closed = post[post["status"] == "closed"]
    feed_from = (pd.to_datetime(data_through) - pd.Timedelta(days=NEW_FEED_DAYS - 1)) if data_through else None
    feed = post[~post["left_truncated"].astype(bool) & (post["status"] == "open")]
    if feed_from is not None:
        feed = feed[pd.to_datetime(feed["first_seen"]) >= feed_from]
    feed = feed.sort_values(["first_seen", "company", "title"], ascending=[False, True, True]).copy()
    mods_by_key = (
        hits[hits["facet"] == "modality"].groupby("posting_key")["label"].agg(lambda x: "; ".join(sorted(set(x))))
    )
    feed["modalities"] = feed["posting_key"].map(mods_by_key).fillna("")
    feed["repost"] = feed["repost_of"].notna()
    feed_cols = ["company", "title", "function", "seniority", "city", "region", "country", "first_seen",
                 "posted_date", "posted_date_precision", "min_degree", "remote", "modalities", "segment",
                 "is_evergreen", "repost", "listed", "apply_url"]
    _write_json(data / "flows.json", {
        "columns": flow_cols,
        "rows": [[_clean(v) for v in row] for row in flow[flow_cols].itertuples(index=False)],
        "names": {c: name_of(c) for c in companies},
        "closure": {
            "closed": len(closed),
            "by_flag": {str(k): int(v) for k, v in closed["closure_flag"].fillna("none").value_counts().items()},
            "pending_close": int(open_all["pending_close"].fillna(False).astype(bool).sum()),
            "sensitivity": records(sens[sens["company"] == "(all)"]) if len(sens) else [],
            "detection": [{**r, "name": name_of(r["company"])} for r in records(detect)] if len(detect) else [],
            "vanish_guards": records(
                streams[streams["n_vanish_guards"] > 0], ["company", "ats", "n_vanish_guards", "last_vanish_guard"]
            ) if "n_vanish_guards" in streams.columns else [],
        },
        "feed": {
            "days": NEW_FEED_DAYS,
            "columns": feed_cols,
            "rows": [[_clean(v) for v in row] for row in feed[feed_cols].itertuples(index=False)],
        },
    })

    # ---- explorer: demand index + velocity ------------------------------------------
    labels = hits.drop_duplicates(["facet", "concept_id"]).set_index(["facet", "concept_id"])["label"].to_dict()
    demand_rows = records(demand, ["facet", "period_start", "company", "concept_id", "mentions", "new_postings", "share"])
    # overall series: sum over companies
    if len(demand):
        tot = demand.drop_duplicates(["period_start", "company"]).groupby("period_start")["new_postings"].sum()
        overall = demand.groupby(["facet", "period_start", "concept_id"])["mentions"].sum().reset_index()
        overall["new_postings"] = overall["period_start"].map(tot)
        overall["share"] = (overall["mentions"] / overall["new_postings"]).round(4)
        overall["company"] = "(all)"
        demand_rows += records(overall, ["facet", "period_start", "company", "concept_id", "mentions", "new_postings", "share"])
    vel_all = velocity.groupby(["week", "function"])[["new_postings", "closed_postings"]].sum().reset_index().assign(company="(all)")
    _write_json(data / "explorer.json", {
        "labels": {f"{f}:{c}": lab for (f, c), lab in labels.items()},
        "demand": demand_rows,
        "velocity": records(pd.concat([velocity, vel_all], ignore_index=True),
                            ["week", "company", "function", "new_postings", "closed_postings"]),
        "alerts": records(alerts),
        "companies": [{"company": c, "name": name_of(c)} for c in companies],
    })

    # ---- survival ----------------------------------------------------------------------
    tests = json.loads((paths.derived / "survival_tests.json").read_text(encoding="utf-8"))
    curves: dict[str, list[dict[str, Any]]] = {}
    for (gt, g), grp in surv_curves.groupby(["group_type", "group"]):
        curves[f"{gt}:{g}"] = records(grp, ["t", "survival", "ci_low", "ci_high", "n_at_risk", "n_events"])
    _write_json(data / "survival.json", {
        "summary": [{**r, "name": name_of(r["group"]) if r["group_type"] == "company" else r["group"]}
                    for r in records(surv_sum)],
        "curves": curves, "tests": tests,
    })

    # ---- distinctive terms + topics --------------------------------------------------------
    by_group: dict[str, list[dict[str, Any]]] = {}
    for (gt, g), grp in terms.groupby(["group_type", "group"]):
        by_group[f"{gt}:{g}"] = records(grp.sort_values("rank"), ["rank", "term", "z", "delta", "count_group", "count_rest"])
    topic_rows = records(topics[topics["company"] == "(all)"], ["topic", "terms", "share"]) if len(topics) else []
    _write_json(data / "terms.json", {
        "groups": by_group, "topics": topic_rows,
        "names": {c: name_of(c) for c in companies},
        "classifier_eval": json.loads((paths.derived / "classifier_eval.json").read_text(encoding="utf-8")),
    })

    # ---- postings table (compact, column-oriented) ----------------------------------------
    mods = (
        hits[hits["facet"] == "modality"].groupby("posting_key")["label"].agg(lambda s: "; ".join(sorted(set(s))))
    )
    table = post.sort_values(["status", "first_seen"], ascending=[False, False]).head(MAX_POSTINGS_IN_TABLE).copy()
    table["modalities"] = table["posting_key"].map(mods).fillna("")
    table["flags"] = [
        "".join(
            code for code, on in (
                ("e", ev), ("n", seg == "non_pharma"), ("u", seg == "unclear"),
                ("p", bool(pend) and st == "open"), ("r", rep is not None and rep == rep),
                ("t", bool(lt)), ("f", fl is not None and fl == fl and fl != "none"),
            ) if on
        )
        for ev, seg, pend, st, rep, lt, fl in zip(
            table["is_evergreen"], table["segment"], table["pending_close"], table["status"],
            table["repost_of"], table["left_truncated"], table["closure_flag"], strict=True,
        )
    ]
    cols = ["company", "title", "function", "seniority", "city", "region", "country", "first_seen",
            "last_seen", "status", "posted_date", "min_degree", "remote", "modalities", "flags", "apply_url"]
    _write_json(data / "postings.json", {
        "columns": cols,
        "rows": [[_clean(v) for v in row] for row in table[cols].itertuples(index=False)],
        "names": {c: name_of(c) for c in companies},
        "truncated": len(post) > MAX_POSTINGS_IN_TABLE, "total": len(post),
    })

    meta = {
        "schema_version": SCHEMA_VERSION,
        "generator": f"pharma-talent-atlas {__version__}",
        "generated_at": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat(),
        "data_through": data_through,
        "simulated": simulated,
        "counts": {
            "companies_with_data": len(companies),
            "postings_tracked": len(post),
            "postings_open": int((post["status"] == "open").sum()),
            "postings_closed": int((post["status"] == "closed").sum()),
            "postings_listed_latest": int(post["listed"].sum()),
            "postings_pending_close": int(
                (post["pending_close"].fillna(False).astype(bool) & (post["status"] == "open")).sum()
            ),
            "closed_flagged": int(
                ((post["status"] == "closed") & post["closure_flag"].notna() & (post["closure_flag"] != "none")).sum()
            ),
            "evergreen_open": int((post["is_evergreen"] & (post["status"] == "open")).sum()),
            "non_pharma_open": int(((post["segment"] == "non_pharma") & (post["status"] == "open")).sum()),
            "new_48h": int(
                (~post["left_truncated"].astype(bool) & (post["status"] == "open")
                 & (pd.to_datetime(post["first_seen"]) >= pd.to_datetime(data_through) - pd.Timedelta(days=1))).sum()
            ) if data_through else 0,
            "postings_with_description": int(post["has_description"].fillna(False).sum()),
            "crawl_days": int(health["crawl_date"].nunique()) if len(health) else 0,
            "repost_links": int(post["repost_of"].notna().sum()),
        },
        "coverage": coverage,
    }
    _write_json(data / "meta.json", meta)
    return meta


def build_downloads(paths: Paths, out: Path) -> list[dict[str, Any]]:
    """CSV + Parquet extracts. Description text is never included."""
    dl = out / "downloads"
    dl.mkdir(parents=True, exist_ok=True)
    post = _read(paths, "postings").merge(
        _read(paths, "features").drop(columns=["company"]), on="posting_key", how="left"
    )
    listing = []
    extracts: dict[str, pd.DataFrame] = {
        "postings": post,
        "ontology_hits": _read(paths, "ontology_hits"),
        "crawl_health": _read(paths, "crawl_health"),
        "velocity_weekly": _read(paths, "velocity_weekly"),
        "stock_flow_daily": _read(paths, "stock_flow_daily"),
        "demand_index": _read(paths, "demand_index"),
        "survival_summary": _read(paths, "survival_summary"),
        "survival_curves": _read(paths, "survival_curves"),
        "shift_alerts": _read(paths, "shift_alerts"),
        "distinctive_terms": _read(paths, "distinctive_terms"),
        "hubs_summary": _read(paths, "hubs_summary"),
    }
    for optional in ("modality_sites", "coverage_strata", "coverage_bias", "detection",
                     "closure_sensitivity", "streams"):
        if (paths.derived / f"{optional}.parquet").exists():
            extracts[optional] = _read(paths, optional)
    for name, df in extracts.items():
        df.to_csv(dl / f"{name}.csv", index=False)
        df.to_parquet(dl / f"{name}.parquet", index=False)
        listing.append({
            "name": name, "rows": len(df), "columns": len(df.columns),
            "csv_bytes": (dl / f"{name}.csv").stat().st_size,
            "parquet_bytes": (dl / f"{name}.parquet").stat().st_size,
        })
    _write_json(out / "data" / "downloads.json", listing)
    return listing


def publish_labeling(out: Path, root: Path) -> bool:
    """Copy the blind labeling page to ``<out>/label/`` (docs/labeling.md).

    Published: the page (``labeling/app/``), the served sheet (``labeling/sheet.json``: ids,
    title, company, location, link) and the aggregate status
    (``docs/human_eval/summary.json`` as ``label/human_eval.json``). Deliberately NOT
    published: ``labeling/machine_labels.json``. Returns False, and publishes nothing, when
    ``root`` has no ``labeling/`` folder.
    """
    src = root / "labeling"
    if not (src / "app" / "index.html").exists() or not (src / "sheet.json").exists():
        return False
    dest = out / "label"
    dest.mkdir(parents=True, exist_ok=True)
    for f in sorted((src / "app").iterdir()):
        if f.is_file():
            shutil.copy(f, dest / f.name)
    shutil.copy(src / "sheet.json", dest / "sheet.json")
    summary = root / "docs" / "human_eval" / "summary.json"
    (dest / "human_eval.json").write_text(
        summary.read_text(encoding="utf-8")
        if summary.exists()
        else '{"status": "none", "display": "No human labels yet"}\n',
        encoding="utf-8",
    )
    return True


def build_site(paths: Paths, methodology_md: Path | None = None) -> Path:
    """Render the whole site into ``paths.site_dir`` (wiped first)."""
    out = paths.site_dir
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    pkg = resources.files("talent_atlas.site")
    static_src = Path(str(pkg.joinpath("static")))
    shutil.copytree(static_src, out / "assets")
    meta = build_data(paths, out)
    build_downloads(paths, out)
    methodology_md = methodology_md or Path("docs/methodology.md")
    methodology_html = (
        render_markdown(methodology_md.read_text(encoding="utf-8"))
        if methodology_md.exists()
        else "<p>docs/methodology.md was not found at build time; see the repository.</p>"
    )
    env = Environment(
        loader=FileSystemLoader(str(pkg.joinpath("templates"))),
        autoescape=select_autoescape(["html"]),
    )
    for filename, title in PAGES:
        html = env.get_template(filename).render(
            pages=PAGES, page=filename, title=title, meta=meta, methodology_html=methodology_html
        )
        (out / filename).write_text(html, encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    if not meta.get("simulated"):  # the simulated demo has no real postings to label
        publish_labeling(out, Path.cwd())
    log.info("site: wrote %s (%d pages)", out, len(PAGES))
    return out
