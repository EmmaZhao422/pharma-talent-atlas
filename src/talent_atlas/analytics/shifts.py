"""Modality demand index and shift alerts.

**Demand index.** For concept ``m`` (a modality, skill or therapeutic area), group ``g``
(company or "all") and period ``p``::

    share(m, g, p) = (# new postings in g during p that mention m) / (# new postings in g during p)

Shares, not counts, so that a company-wide hiring surge or freeze does not read as a
modality shift.

**Shift alert.** Compare a recent window against a baseline window. With ``k_r`` of ``n_r``
recent postings mentioning the concept and ``k_b`` of ``n_b`` baseline postings, we model
mentions as Poisson with exposure = number of postings. Conditional on ``k_r + k_b`` the
recent count is Binomial(k_r + k_b, n_r / (n_r + n_b)) under the null of equal rates
(Przyborowski & Wilenski 1940), which gives an exact two-sided p-value even for small
counts. A two-proportion z-score is reported alongside for intuition. P-values across all
(group, concept) tests are adjusted with Benjamini-Hochberg (1995) to control the false
discovery rate; alerts are tests with ``q <= alpha`` and a minimum effect size.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats


def benjamini_hochberg(p_values: list[float] | np.ndarray) -> np.ndarray:
    """BH step-up adjusted p-values (q-values), same order as the input."""
    p = np.asarray(p_values, dtype=float)
    n = len(p)
    if n == 0:
        return p
    order = np.argsort(p)
    ranked = p[order] * n / np.arange(1, n + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.clip(q, 0, 1)
    return out


@dataclass(frozen=True)
class RateTest:
    rate_recent: float
    rate_baseline: float
    rate_ratio: float
    z: float
    p_value: float


def poisson_rate_test(k_recent: int, n_recent: int, k_base: int, n_base: int) -> RateTest:
    """Exact conditional test for equality of two Poisson rates with exposures n_*.

    ``rate_ratio`` uses a +0.5 continuity correction so that it is finite when a count is 0.
    """
    if n_recent <= 0 or n_base <= 0:
        raise ValueError("exposures must be positive")
    total = k_recent + k_base
    p0 = n_recent / (n_recent + n_base)
    p_value = 1.0 if total == 0 else float(stats.binomtest(k_recent, total, p0).pvalue)
    r_recent = k_recent / n_recent
    r_base = k_base / n_base
    ratio = ((k_recent + 0.5) / n_recent) / ((k_base + 0.5) / n_base)
    pooled = total / (n_recent + n_base)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n_recent + 1 / n_base)) if 0 < pooled < 1 else 0.0
    z = (r_recent - r_base) / se if se > 0 else 0.0
    return RateTest(r_recent, r_base, ratio, z, p_value)


def demand_index(
    postings: pd.DataFrame, hits: pd.DataFrame, facet: str, period: str = "week"
) -> pd.DataFrame:
    """Share of new postings mentioning each concept, per company and period.

    ``postings``: posting_key, company, first_seen, left_truncated (left-truncated postings
    are excluded: they are not "new"). ``hits``: posting_key, facet, concept_id.
    Returns: period_start, company, concept_id, mentions, new_postings, share.
    """
    df = postings[~postings["left_truncated"].astype(bool)][["posting_key", "company", "first_seen"]].copy()
    cols = ["period_start", "company", "concept_id", "mentions", "new_postings", "share"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    d = pd.to_datetime(df["first_seen"])
    if period == "week":
        df["period_start"] = (d - pd.to_timedelta(d.dt.day_of_week, unit="D")).dt.date
    elif period == "month":
        df["period_start"] = d.dt.to_period("M").dt.start_time.dt.date
    else:
        raise ValueError("period must be 'week' or 'month'")
    totals = df.groupby(["period_start", "company"]).size().rename("new_postings").reset_index()
    h = hits[hits["facet"] == facet][["posting_key", "concept_id"]].drop_duplicates()
    merged = df.merge(h, on="posting_key", how="inner")
    counts = (
        merged.groupby(["period_start", "company", "concept_id"]).size().rename("mentions").reset_index()
    )
    out = counts.merge(totals, on=["period_start", "company"], how="left")
    out["share"] = (out["mentions"] / out["new_postings"]).round(4)
    return out.sort_values(cols[:3]).reset_index(drop=True)[cols]


def shift_alerts(
    postings: pd.DataFrame,
    hits: pd.DataFrame,
    *,
    as_of: pd.Timestamp | None = None,
    recent_days: int = 28,
    baseline_days: int = 84,
    alpha: float = 0.1,
    min_recent_postings: int = 20,
    min_mentions: int = 5,
    min_ratio: float = 1.5,
) -> pd.DataFrame:
    """Test every (company, facet, concept) for a change in mention rate.

    Returns one row per test with columns: company, facet, concept_id, k_recent, n_recent,
    k_baseline, n_baseline, share_recent, share_baseline, rate_ratio, z, p_value, q_value,
    direction, alert. Sorted by q-value.
    """
    cols = [
        "company", "facet", "concept_id", "k_recent", "n_recent", "k_baseline", "n_baseline",
        "share_recent", "share_baseline", "rate_ratio", "z", "p_value", "q_value", "direction",
        "alert",
    ]
    df = postings[~postings["left_truncated"].astype(bool)][["posting_key", "company", "first_seen"]].copy()
    if df.empty:
        return pd.DataFrame(columns=cols)
    df["first_seen"] = pd.to_datetime(df["first_seen"])
    as_of = as_of or df["first_seen"].max()
    recent_start = as_of - pd.Timedelta(days=recent_days - 1)
    base_start = recent_start - pd.Timedelta(days=baseline_days)
    df = df[(df["first_seen"] >= base_start) & (df["first_seen"] <= as_of)]
    df["window"] = np.where(df["first_seen"] >= recent_start, "recent", "baseline")
    all_co = df.assign(company="(all)")
    df = pd.concat([df, all_co], ignore_index=True)
    n = df.groupby(["company", "window"]).size().unstack(fill_value=0)
    h = hits[["posting_key", "facet", "concept_id"]].drop_duplicates()
    k = (
        df.merge(h, on="posting_key")
        .groupby(["company", "facet", "concept_id", "window"]).size().unstack(fill_value=0)
    )
    rows = []
    for (company, facet, concept), counts in k.iterrows():
        n_r = int(n.loc[company].get("recent", 0))
        n_b = int(n.loc[company].get("baseline", 0))
        if n_r < min_recent_postings or n_b < min_recent_postings:
            continue
        k_r, k_b = int(counts.get("recent", 0)), int(counts.get("baseline", 0))
        if k_r + k_b < min_mentions:
            continue
        t = poisson_rate_test(k_r, n_r, k_b, n_b)
        rows.append(
            {
                "company": company, "facet": facet, "concept_id": concept,
                "k_recent": k_r, "n_recent": n_r, "k_baseline": k_b, "n_baseline": n_b,
                "share_recent": round(t.rate_recent, 4), "share_baseline": round(t.rate_baseline, 4),
                "rate_ratio": round(t.rate_ratio, 3), "z": round(t.z, 3), "p_value": t.p_value,
            }
        )
    if not rows:
        return pd.DataFrame(columns=cols)
    out = pd.DataFrame(rows)
    out["q_value"] = benjamini_hochberg(out["p_value"].to_numpy())
    out["direction"] = np.where(out["rate_ratio"] >= 1, "up", "down")
    big = (out["rate_ratio"] >= min_ratio) | (out["rate_ratio"] <= 1 / min_ratio)
    out["alert"] = (out["q_value"] <= alpha) & big
    return out.sort_values(["q_value", "company", "concept_id"]).reset_index(drop=True)[cols]
