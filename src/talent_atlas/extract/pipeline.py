"""Extraction pipeline: descriptions + lifecycle postings -> feature tables."""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import asdict
from typing import Any

import pandas as pd

from talent_atlas.extract.boilerplate import fit_boilerplate
from talent_atlas.extract.classify import (
    classify_rules,
    cross_validate_function_model,
    evaluate_rules_on_gold,
    train_function_model,
)
from talent_atlas.extract.fightin_words import distinctive_terms, tokenize
from talent_atlas.extract.ontology import Ontology, default_ontology
from talent_atlas.extract.requirements import parse_requirements
from talent_atlas.extract.salary import parse_salary
from talent_atlas.extract.topics import fit_topics
from talent_atlas.storage.snapshots import DescriptionStore, FeatureStore
from talent_atlas.textutil import is_english

log = logging.getLogger(__name__)

EXTRACTOR_VERSION = "0.1.0"  # bump when ontology / parsers change materially
RD_FUNCTIONS = ("research", "clinical_development", "data_computational")
MODEL_MIN_CONFIDENCE = 0.5
TRAIN_MAX_DOCS = 6000  # deterministic sample caps keep the daily run to a few minutes
CV_MAX_DOCS = 3000
MAX_TERM_CORPUS = 12000  # distinct descriptions used for term statistics


def describe_text(
    text: str, boiler: Any, ontology: Ontology
) -> tuple[dict[str, Any], str]:
    """Extract everything that depends only on the description text.

    Returns ``(feature_row, core_text)``; the row is what the FeatureStore persists.
    """
    core, pay, share = boiler.split(text)
    req = parse_requirements(core)
    salary = parse_salary(pay) or parse_salary(text)
    hits = ontology.match("", core)
    row: dict[str, Any] = {
        "extractor_version": EXTRACTOR_VERSION,
        "text_chars": len(text),
        "core_chars": len(core),
        "boilerplate_share": round(share, 4),
        "is_english": is_english(core or text),
        "hits": [[h.facet, h.concept_id, h.count] for h in hits],
        "degrees": req.degrees,
        "min_degree": req.min_degree,
        "max_degree": req.max_degree,
        "phd_mentioned": req.phd_mentioned,
        "min_years": req.min_years,
        "max_years": req.max_years,
        "salary": None,
    }
    if salary:
        row["salary"] = {k: v for k, v in asdict(salary).items() if k != "source_text"}
    return row, core


def run_extraction(
    postings: pd.DataFrame,
    descriptions: DescriptionStore,
    features: FeatureStore,
    as_of: dt.date,
    ontology: Ontology | None = None,
    *,
    max_term_docs: int = 2500,
    n_topics: int = 12,
) -> dict[str, Any]:
    """Run all extraction steps. Returns a dict of DataFrames / JSON-able objects:
    ``features``, ``ontology_hits``, ``distinctive_terms``, ``topics``, ``classifier_eval``.
    """
    ontology = ontology or default_ontology()
    labels = ontology.labels()
    # Parquet round-trips missing strings as NaN; normalise to None once.
    postings = postings.astype(object).where(postings.notna(), None)
    feature_rows: list[dict[str, Any]] = []
    hit_rows: list[dict[str, Any]] = []
    core_by_hash: dict[tuple[str, str], str] = {}

    for company, grp in postings.groupby("company", sort=True):
        texts = descriptions.load(company)
        stored = features.load(company)
        needed = set(grp["description_hash"].dropna().unique())
        boiler = fit_boilerplate([texts[h] for h in sorted(texts)])
        desc_feats: dict[str, dict[str, Any]] = {}
        fresh: dict[str, dict[str, Any]] = {}
        for h in sorted(needed):
            if h in texts:
                cached = stored.get(h)
                if cached is not None and cached.get("extractor_version") == EXTRACTOR_VERSION:
                    # already extracted with this extractor: reuse the stored facts and only
                    # recompute the (cheap) core text needed for corpus statistics
                    desc_feats[h] = cached
                    core_by_hash[(company, h)] = boiler.split(texts[h])[0]
                    continue
                row, core = describe_text(texts[h], boiler, ontology)
                row["description_hash"] = h
                desc_feats[h] = row
                core_by_hash[(company, h)] = core
                fresh[h] = row
            elif h in stored:
                desc_feats[h] = stored[h]  # text not available here: reuse stored facts
        if fresh:
            features.add(company, as_of, fresh)
        for rec in grp.itertuples(index=False):
            title = rec.title or ""
            rule = classify_rules(title, getattr(rec, "department", None))
            d = desc_feats.get(rec.description_hash) if rec.description_hash else None
            sal = (d or {}).get("salary") or {}
            feature_rows.append(
                {
                    "posting_key": rec.posting_key,
                    "company": company,
                    "function": rule.function,
                    "function_source": rule.function_source,
                    "function_confidence": 1.0 if rule.function_source != "none" else None,
                    "seniority": rule.seniority,
                    "has_description": d is not None,
                    "text_chars": (d or {}).get("text_chars"),
                    "core_chars": (d or {}).get("core_chars"),
                    "boilerplate_share": (d or {}).get("boilerplate_share"),
                    "is_english": (d or {}).get("is_english"),
                    "min_degree": (d or {}).get("min_degree"),
                    "max_degree": (d or {}).get("max_degree"),
                    "phd_mentioned": bool((d or {}).get("phd_mentioned", False)),
                    "min_years": (d or {}).get("min_years"),
                    "max_years": (d or {}).get("max_years"),
                    "salary_min": sal.get("minimum"),
                    "salary_max": sal.get("maximum"),
                    "salary_currency": sal.get("currency"),
                    "salary_period": sal.get("period"),
                    "salary_annual_min": sal.get("annual_min"),
                    "salary_annual_max": sal.get("annual_max"),
                    "extractor_version": (d or {}).get("extractor_version"),
                }
            )
            merged: dict[tuple[str, str], list[Any]] = {}
            for facet, cid, count in (d or {}).get("hits") or []:
                merged[(facet, cid)] = [count, False]
            for h in ontology.match(title, ""):
                entry = merged.setdefault((h.facet, h.concept_id), [0, False])
                entry[0] += h.count
                entry[1] = True
            for (facet, cid), (count, in_title) in sorted(merged.items()):
                hit_rows.append(
                    {
                        "posting_key": rec.posting_key,
                        "facet": facet,
                        "concept_id": cid,
                        "label": labels.get((facet, cid), cid),
                        "count": int(count),
                        "in_title": bool(in_title),
                    }
                )

    feats = pd.DataFrame(feature_rows)
    hits = pd.DataFrame(
        hit_rows, columns=["posting_key", "facet", "concept_id", "label", "count", "in_title"]
    )
    # ---- model layer for postings the rules could not place ------------------------
    log.info("extract: %d feature rows built; training the function model", len(feats))
    key_to_core = {
        rec.posting_key: core_by_hash.get((rec.company, rec.description_hash), "")
        for rec in postings.itertuples(index=False)
    }
    titles = dict(zip(postings["posting_key"], postings["title"].fillna(""), strict=True))
    classifier_eval: dict[str, Any] = {"gold_rules": evaluate_rules_on_gold()}
    if not feats.empty:
        silver = feats[(feats["function_source"] == "title_rule") & feats["has_description"]]
        silver = silver[silver["posting_key"].map(lambda k: bool(key_to_core.get(k)))]
        train = silver.sample(n=TRAIN_MAX_DOCS, random_state=0) if len(silver) > TRAIN_MAX_DOCS else silver
        model = train_function_model(
            [titles[k] for k in train["posting_key"]],
            [key_to_core[k] for k in train["posting_key"]],
            train["function"].tolist(),
        )
        if model is not None:
            sample = silver.sample(n=CV_MAX_DOCS, random_state=0) if len(silver) > CV_MAX_DOCS else silver
            classifier_eval["silver_cv"] = cross_validate_function_model(
                [titles[k] for k in sample["posting_key"]],
                [key_to_core[k] for k in sample["posting_key"]],
                sample["function"].tolist(),
                sample["company"].tolist(),
            )
            todo = feats[(feats["function_source"] == "none") & feats["has_description"]]
            todo = todo[todo["posting_key"].map(lambda k: bool(key_to_core.get(k)))]
            if not todo.empty:
                pred, conf = model.predict(
                    [titles[k] for k in todo["posting_key"]],
                    [key_to_core[k] for k in todo["posting_key"]],
                )
                accept = conf >= MODEL_MIN_CONFIDENCE
                idx = todo.index[accept]
                feats.loc[idx, "function"] = [p for p, a in zip(pred, accept, strict=True) if a]
                feats.loc[idx, "function_source"] = "model"
                feats.loc[idx, "function_confidence"] = [
                    round(float(c), 3) for c, a in zip(conf, accept, strict=True) if a
                ]
                classifier_eval["model_applied"] = {
                    "unplaced": len(todo), "accepted": int(accept.sum()),
                    "min_confidence": MODEL_MIN_CONFIDENCE,
                }
        else:
            classifier_eval["silver_cv"] = {"cv": "skipped (too little labelled text)"}
        feats["is_rd"] = feats["function"].isin(RD_FUNCTIONS)

    # ---- distinctive terms (Fightin' Words) and topics ----------------------------
    log.info("extract: features and classification done; computing term statistics")
    terms = _distinctive(postings, feats, core_by_hash, max_term_docs)
    log.info("extract: distinctive terms done; fitting topics")
    topics = _topics(postings, core_by_hash, n_topics)
    return {
        "features": feats,
        "ontology_hits": hits,
        "distinctive_terms": terms,
        "topics": topics,
        "classifier_eval": classifier_eval,
    }


def _distinct_docs(
    postings: pd.DataFrame, core_by_hash: dict[tuple[str, str], str]
) -> pd.DataFrame:
    """One row per distinct (company, description) in English: the unit for corpus
    statistics. Non-English descriptions are left out, otherwise the most "distinctive"
    terms of a company are German or Danish function words."""
    df = postings.dropna(subset=["description_hash"]).drop_duplicates(["company", "description_hash"])
    df = df[[(c, h) in core_by_hash for c, h in zip(df["company"], df["description_hash"], strict=True)]]
    df = df.assign(
        core=[core_by_hash[(c, h)] for c, h in zip(df["company"], df["description_hash"], strict=True)]
    )
    return df[[is_english(t) for t in df["core"]]]


def _distinctive(
    postings: pd.DataFrame,
    feats: pd.DataFrame,
    core_by_hash: dict[tuple[str, str], str],
    max_docs: int,
) -> pd.DataFrame:
    cols = ["group_type", "group", "rank", "term", "z", "delta", "count_group", "count_rest"]
    docs = _distinct_docs(postings, core_by_hash)
    if docs.empty:
        return pd.DataFrame(columns=cols)
    docs = docs.merge(feats[["posting_key", "function"]], on="posting_key", how="left")
    # cap the corpus (deterministic sample), then tokenise every document exactly once
    if len(docs) > MAX_TERM_CORPUS:
        docs = docs.sample(n=MAX_TERM_CORPUS, random_state=0)
    docs = docs.assign(tokens=[tokenize(t) for t in docs["core"]])
    rows: list[dict[str, Any]] = []
    for group_type, column in (("company", "company"), ("function", "function")):
        grouped: dict[str, list[list[str]]] = {}
        for name, grp in docs.groupby(column, sort=True):
            if len(grp) < 5:
                continue
            sample = grp.sample(n=max_docs, random_state=0) if len(grp) > max_docs else grp
            grouped[str(name)] = sample["tokens"].tolist()
        if len(grouped) < 2:
            continue
        for name, scores in distinctive_terms(grouped).items():
            for rank, s in enumerate(scores, start=1):
                rows.append(
                    {"group_type": group_type, "group": name, "rank": rank, "term": s.term,
                     "z": round(s.z, 3), "delta": round(s.delta, 4),
                     "count_group": s.count_group, "count_rest": s.count_rest}
                )
    return pd.DataFrame(rows, columns=cols)


def _topics(
    postings: pd.DataFrame, core_by_hash: dict[tuple[str, str], str], n_topics: int
) -> pd.DataFrame:
    cols = ["topic", "terms", "company", "share"]
    docs = _distinct_docs(postings, core_by_hash)
    if len(docs) > 4000:
        docs = docs.sample(n=4000, random_state=0)
    model = fit_topics(docs["core"].tolist(), n_topics=n_topics) if len(docs) else None
    if model is None:
        return pd.DataFrame(columns=cols)
    weights = pd.DataFrame(model.doc_topic, index=docs["company"].to_numpy())
    by_company = weights.groupby(level=0).mean()
    overall = weights.mean(axis=0)
    rows = []
    for t, terms in enumerate(model.topics):
        rows.append({"topic": t, "terms": ", ".join(terms), "company": "(all)",
                     "share": round(float(overall[t]), 4)})
        for company, share in by_company[t].items():
            rows.append({"topic": t, "terms": ", ".join(terms), "company": company,
                         "share": round(float(share), 4)})
    return pd.DataFrame(rows, columns=cols)
