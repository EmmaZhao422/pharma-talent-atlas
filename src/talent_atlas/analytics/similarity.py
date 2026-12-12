"""Company similarity by skill / modality profile.

Build a company x concept matrix ``C`` where ``C[c, m]`` is the *share* of company c's
postings that mention concept m; weight by ``idf(m) = ln((1 + N) / (1 + df_m)) + 1`` with
``df_m`` the number of companies mentioning m at all (smooth IDF, as in scikit-learn);
similarity is the cosine between weighted rows.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def company_concept_matrix(
    postings: pd.DataFrame, hits: pd.DataFrame, facets: tuple[str, ...] = ("skill", "modality")
) -> pd.DataFrame:
    """Share of each company's postings mentioning each concept (rows: companies)."""
    n = postings.groupby("company")["posting_key"].nunique()
    h = hits[hits["facet"].isin(facets)][["posting_key", "facet", "concept_id"]].drop_duplicates()
    h = h.merge(postings[["posting_key", "company"]], on="posting_key")
    h["concept"] = h["facet"] + ":" + h["concept_id"]
    counts = h.groupby(["company", "concept"]).size().unstack(fill_value=0)
    counts = counts.reindex(n.index, fill_value=0)
    return counts.div(n, axis=0)


def tfidf_cosine(matrix: pd.DataFrame) -> pd.DataFrame:
    """Cosine similarity between rows after smooth-IDF weighting of the columns."""
    if matrix.empty:
        return pd.DataFrame()
    x = matrix.to_numpy(dtype=float)
    n = x.shape[0]
    df = (x > 0).sum(axis=0)
    idf = np.log((1 + n) / (1 + df)) + 1.0
    w = x * idf
    norms = np.linalg.norm(w, axis=1, keepdims=True)
    unit = np.divide(w, norms, out=np.zeros_like(w), where=norms > 0)
    sim = unit @ unit.T
    return pd.DataFrame(sim, index=matrix.index, columns=matrix.index)


def nearest_companies(similarity: pd.DataFrame, k: int = 5) -> pd.DataFrame:
    rows = []
    for company in similarity.index:
        s = similarity.loc[company].drop(company).sort_values(ascending=False).head(k)
        for rank, (other, value) in enumerate(s.items(), start=1):
            rows.append({"company": company, "rank": rank, "other": other,
                         "similarity": round(float(value), 4)})
    return pd.DataFrame(rows, columns=["company", "rank", "other", "similarity"])
