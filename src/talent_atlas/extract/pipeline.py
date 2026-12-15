"""Extraction pipeline: descriptions + lifecycle postings -> feature tables.

Everything that needs the description *text* happens once, in :func:`describe_text`, at the
moment the text is available (right after the crawl), and its result is stored in
``data/features``: ontology hits, degree / experience / pay facts, language, the description's
**term set** over the public vocabulary (``extract/vocab.py``) and its repost **sketch**
(``lifecycle/reposts.py``). Every corpus-level output (the function model, distinctive terms
and their bootstrap intervals, topics) is computed from those stored facts, never from text,
so a build from a fresh clone of the repository gives the same tables as a build on the
machine that crawled. (The first version computed them from text and the site published by
CI lost its distinctive-terms page and every model-assigned function.)
"""

from __future__ import annotations

import datetime as dt
import logging
import warnings
from dataclasses import asdict
from typing import Any

import numpy as np
import pandas as pd

from talent_atlas.extract import vocab as term_vocab
from talent_atlas.extract.boilerplate import fit_boilerplate, title_stem
from talent_atlas.extract.classify import (
    classify_rules,
    cross_validate_function_model,
    evaluate_rules_on_gold,
    train_function_model,
)
from talent_atlas.extract.fightin_words import distinctive_from_presence
from talent_atlas.extract.ontology import Ontology, default_ontology
from talent_atlas.extract.requirements import parse_requirements
from talent_atlas.extract.salary import parse_salary
from talent_atlas.extract.scope import classify_segment, evergreen_reason
from talent_atlas.extract.topics import fit_topics_from_presence
from talent_atlas.lifecycle.reposts import sketch_text
from talent_atlas.storage.snapshots import DescriptionStore, FeatureStore
from talent_atlas.textutil import detect_language, is_english, scrub_pii

log = logging.getLogger(__name__)

# Bump when ontology / parsers / vocabulary change materially. 0.2.0 (review round 1):
# term sets + sketches + language, modality context guards, degree-parser fixes.
EXTRACTOR_VERSION = "0.2.1"
RD_FUNCTIONS = ("research", "clinical_development", "data_computational")
MODEL_MIN_CONFIDENCE = 0.5
TRAIN_MAX_DOCS = 6000  # deterministic sample caps keep the daily run to a few minutes
CV_MAX_DOCS = 3000
MAX_TERM_CORPUS = 20000  # distinct descriptions used for term statistics
BOOTSTRAP_REPLICATES = 200


def describe_text(
    text: str, boiler: Any, ontology: Ontology
) -> tuple[dict[str, Any], str]:
    """Extract everything that depends only on the description text.

    Returns ``(feature_row, core_text)``; the row is what the FeatureStore persists. It
    holds derived facts only: no sentence of the description can be recovered from it.
    """
    text = scrub_pii(text)  # texts stored before the scrubber was hardened pass through it again
    core, pay, share = boiler.split(text)
    req = parse_requirements(core)
    salary = parse_salary(pay) or parse_salary(text)
    hits = ontology.match("", core)
    english = is_english(core or text)
    row: dict[str, Any] = {
        "extractor_version": EXTRACTOR_VERSION,
        "text_chars": len(text),
        "core_chars": len(core),
        "boilerplate_share": round(share, 4),
        "is_english": english,
        "lang": detect_language(core or text),
        "hits": [[h.facet, h.concept_id, h.count] for h in hits],
        "degrees": req.degrees,
        "min_degree": req.min_degree,
        "max_degree": req.max_degree,
        "phd_mentioned": req.phd_mentioned,
        "min_years": req.min_years,
        "max_years": req.max_years,
        "salary": None,
        # term set over the public vocabulary (English text only; strict boilerplate removal,
        # see extract/boilerplate.py) and the repost sketch
        "terms": term_vocab.encode(term_vocab.term_ids(boiler.split(text, strict=True)[0])) if english else [],
        "sketch": sketch_text(text),
    }
    if salary:
        row["salary"] = {k: v for k, v in asdict(salary).items() if k != "source_text"}
    return row, core


def _terms_text(ids: list[int], vocab: tuple[str, ...]) -> str:
    """The vocabulary terms of a description as a pseudo-document for the function model."""
    return " . ".join(vocab[i] for i in ids if i < len(vocab))


def run_extraction(
    postings: pd.DataFrame,
    descriptions: DescriptionStore,
    features: FeatureStore,
    as_of: dt.date,
    ontology: Ontology | None = None,
    *,
    max_term_docs: int = 2500,
    n_topics: int = 12,
    n_boot: int = BOOTSTRAP_REPLICATES,
) -> dict[str, Any]:
    """Run all extraction steps. Returns a dict of DataFrames / JSON-able objects:
    ``features``, ``ontology_hits``, ``distinctive_terms``, ``topics``, ``classifier_eval``.
    """
    ontology = ontology or default_ontology()
    labels = ontology.labels()
    vocab = term_vocab.load_vocab()
    # Parquet round-trips missing strings as NaN; normalise to None once.
    postings = postings.astype(object).where(postings.notna(), None)
    feature_rows: list[dict[str, Any]] = []
    hit_rows: list[dict[str, Any]] = []
    terms_by_hash: dict[tuple[str, str], list[int]] = {}
    n_stale = 0

    for company, grp in postings.groupby("company", sort=True):
        texts = descriptions.load(company)
        stored = features.load(company)
        needed = set(grp["description_hash"].dropna().unique())
        desc_feats: dict[str, dict[str, Any]] = {}
        fresh: dict[str, dict[str, Any]] = {}
        todo = sorted(
            h for h in needed
            if h in texts and (stored.get(h) or {}).get("extractor_version") != EXTRACTOR_VERSION
        )
        boiler = None
        if todo:
            stems: dict[str, set[str]] = {}
            for h, title in zip(grp["description_hash"], grp["title"], strict=True):
                if h:
                    stems.setdefault(h, set()).add(title_stem(title or ""))
            order = sorted(texts)
            boiler = fit_boilerplate(
                [scrub_pii(texts[h]) for h in order], stems=[stems.get(h, set()) for h in order]
            )
        for h in sorted(needed):
            cached = stored.get(h)
            if cached is not None and cached.get("extractor_version") == EXTRACTOR_VERSION:
                desc_feats[h] = cached
            elif h in texts and boiler is not None:
                row, _core = describe_text(texts[h], boiler, ontology)
                row["description_hash"] = h
                desc_feats[h] = row
                fresh[h] = row
            elif cached is not None:
                # text not available here: keep the facts of the older extractor version
                desc_feats[h] = cached
                n_stale += 1
        if fresh:
            features.add(company, as_of, fresh)
        for h, d in desc_feats.items():
            if d.get("terms"):
                terms_by_hash[(company, h)] = term_vocab.decode(d["terms"])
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
                    "lang": (d or {}).get("lang"),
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
                    "segment": classify_segment(
                        company, title, getattr(rec, "department", None), rule.function
                    ),
                    "evergreen_reason": evergreen_reason(
                        title, getattr(rec, "posted_date", None),
                        getattr(rec, "posted_date_precision", None), _as_date(getattr(rec, "last_seen", None)),
                    ),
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
    if n_stale:
        log.warning(
            "extract: %d descriptions keep features of an older extractor version "
            "(their text is not available here)", n_stale,
        )
    # ---- model layer for postings the rules could not place ------------------------
    log.info("extract: %d feature rows built; training the function model", len(feats))
    key_to_terms = {
        rec.posting_key: terms_by_hash.get((rec.company, rec.description_hash), [])
        for rec in postings.itertuples(index=False)
    }
    titles = dict(zip(postings["posting_key"], postings["title"].fillna(""), strict=True))
    classifier_eval: dict[str, Any] = {"gold_rules": evaluate_rules_on_gold()}
    if not feats.empty:
        silver = feats[(feats["function_source"] == "title_rule") & feats["has_description"]]
        silver = silver[silver["posting_key"].map(lambda k: bool(key_to_terms.get(k)))]
        train = silver.sample(n=TRAIN_MAX_DOCS, random_state=0) if len(silver) > TRAIN_MAX_DOCS else silver
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)  # scikit-learn deprecation chatter
            model = train_function_model(
                [titles[k] for k in train["posting_key"]],
                [_terms_text(key_to_terms[k], vocab) for k in train["posting_key"]],
                train["function"].tolist(),
            )
            if model is not None:
                sample = silver.sample(n=CV_MAX_DOCS, random_state=0) if len(silver) > CV_MAX_DOCS else silver
                classifier_eval["silver_cv"] = cross_validate_function_model(
                    [titles[k] for k in sample["posting_key"]],
                    [_terms_text(key_to_terms[k], vocab) for k in sample["posting_key"]],
                    sample["function"].tolist(),
                    sample["company"].tolist(),
                )
                todo_df = feats[(feats["function_source"] == "none") & feats["has_description"]]
                todo_df = todo_df[todo_df["posting_key"].map(lambda k: bool(key_to_terms.get(k)))]
                if not todo_df.empty:
                    pred, conf = model.predict(
                        [titles[k] for k in todo_df["posting_key"]],
                        [_terms_text(key_to_terms[k], vocab) for k in todo_df["posting_key"]],
                    )
                    accept = conf >= MODEL_MIN_CONFIDENCE
                    idx = todo_df.index[accept]
                    feats.loc[idx, "function"] = [p for p, a in zip(pred, accept, strict=True) if a]
                    feats.loc[idx, "function_source"] = "model"
                    feats.loc[idx, "function_confidence"] = [
                        round(float(c), 3) for c, a in zip(conf, accept, strict=True) if a
                    ]
                    classifier_eval["model_applied"] = {
                        "unplaced": len(todo_df), "accepted": int(accept.sum()),
                        "min_confidence": MODEL_MIN_CONFIDENCE,
                    }
            else:
                classifier_eval["silver_cv"] = {"cv": "skipped (too little labelled text)"}
        feats["is_rd"] = feats["function"].isin(RD_FUNCTIONS)
        # the model can still move a posting into donor_center; segment follows the final function
        feats.loc[feats["function"] == "donor_center", "segment"] = "non_pharma"
        feats["is_evergreen"] = feats["evergreen_reason"].notna()

    # ---- distinctive terms (Fightin' Words) and topics ----------------------------
    log.info("extract: features and classification done; computing term statistics")
    docs = _distinct_docs(postings, feats, terms_by_hash)
    terms = _distinctive(docs, vocab, max_term_docs, n_boot)
    log.info("extract: distinctive terms done; fitting topics")
    topics = _topics(docs, vocab, n_topics)
    classifier_eval["term_corpus"] = {
        "descriptions_with_term_set": len(docs),
        "vocabulary_size": len(vocab),
        "bootstrap_replicates": n_boot,
        "stale_feature_rows": n_stale,
    }
    return {
        "features": feats,
        "ontology_hits": hits,
        "distinctive_terms": terms,
        "topics": topics,
        "classifier_eval": classifier_eval,
    }


def _as_date(value: Any) -> dt.date | None:
    if value is None or (isinstance(value, float) and np.isnan(value)) or value is pd.NaT:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _distinct_docs(
    postings: pd.DataFrame, feats: pd.DataFrame, terms_by_hash: dict[tuple[str, str], list[int]]
) -> pd.DataFrame:
    """One row per distinct (company, description) that has a term set (English text): the
    unit for corpus statistics. Non-English descriptions are left out, otherwise the most
    "distinctive" terms of a company are German or Danish function words."""
    cols = ["posting_key", "company", "description_hash", "title", "function", "ids"]
    if postings.empty or not terms_by_hash:
        return pd.DataFrame(columns=cols)
    df = postings.dropna(subset=["description_hash"]).sort_values("posting_key")
    df = df.drop_duplicates(["company", "description_hash"])
    df = df[[(c, h) in terms_by_hash for c, h in zip(df["company"], df["description_hash"], strict=True)]]
    df = df.assign(ids=[terms_by_hash[(c, h)] for c, h in zip(df["company"], df["description_hash"], strict=True)])
    df = df.merge(feats[["posting_key", "function"]], on="posting_key", how="left")
    if len(df) > MAX_TERM_CORPUS:
        df = df.sample(n=MAX_TERM_CORPUS, random_state=0).sort_values("posting_key")
    return df[cols].reset_index(drop=True)


def _presence(docs: pd.DataFrame, n_terms: int) -> Any:
    import scipy.sparse as sp

    rows = np.repeat(np.arange(len(docs)), [len(ids) for ids in docs["ids"]])
    cols = np.fromiter((i for ids in docs["ids"] for i in ids), dtype=np.int64, count=len(rows))
    keep = cols < n_terms
    return sp.csr_matrix((np.ones(int(keep.sum())), (rows[keep], cols[keep])), shape=(len(docs), n_terms))


def _distinctive(docs: pd.DataFrame, vocab: tuple[str, ...], max_docs: int, n_boot: int) -> pd.DataFrame:
    cols = ["group_type", "group", "rank", "term", "z", "delta", "delta_lo", "delta_hi", "stable",
            "count_group", "count_rest"]
    if docs.empty or not vocab:
        return pd.DataFrame(columns=cols)
    rows: list[dict[str, Any]] = []
    for group_type, column in (("company", "company"), ("function", "function")):
        parts = []
        for _name, grp in docs.groupby(column, sort=True):
            if len(grp) < 5:
                continue
            parts.append(grp.sample(n=max_docs, random_state=0).sort_values("posting_key") if len(grp) > max_docs else grp)
        if len(parts) < 2:
            continue
        sub = pd.concat(parts, ignore_index=True)
        scored = distinctive_from_presence(
            _presence(sub, len(vocab)), sub[column].astype(str).tolist(), vocab,
            clusters=[title_stem(t or "") for t in sub["title"]], n_boot=n_boot, seed=0,
        )
        rows.extend({"group_type": group_type, **r} for r in scored)
    return pd.DataFrame(rows, columns=cols)


def _topics(docs: pd.DataFrame, vocab: tuple[str, ...], n_topics: int) -> pd.DataFrame:
    cols = ["topic", "terms", "company", "share"]
    if docs.empty or not vocab:
        return pd.DataFrame(columns=cols)
    if len(docs) > 4000:
        docs = docs.sample(n=4000, random_state=0).sort_values("posting_key")
    model = fit_topics_from_presence(_presence(docs, len(vocab)), vocab, n_topics=n_topics)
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
