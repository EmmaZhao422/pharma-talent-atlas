"""Coverage bias: what the missing companies could do to a headline number.

The registry lists 50 companies; a third of them cannot be read (their only route is gated,
disallowed or unknown). Any statement of the form "x% of big-pharma postings are ..." is
computed on the covered companies only. This module does not pretend to fix that. It does
three honest things with what is known about the *missing* companies, namely their rank and
their headquarters region:

1. **Who is missing** (:func:`coverage_by_stratum`): coverage by stratum, where a stratum is
   headquarters region x rank tier.
2. **A post-stratified estimate** (:func:`poststratified_share`): each covered company's
   postings are weighted by ``N_h / n_h`` (companies in the stratum / covered companies in
   it), i.e. covered companies stand in for the missing companies *of their own stratum*.
   This removes bias only to the extent that missing companies resemble covered ones in the
   same stratum (missing at random within strata), which nobody can check from here. A
   stratum with no covered company cannot be represented at all and is reported.
3. **Worst-case bounds** (:func:`manski_bounds`), which assume nothing about the missing
   companies' mix: if a share ``m`` of all top-50 postings sits at missing companies, a
   share observed as ``p`` among covered postings lies in ``[p (1 - m), p (1 - m) + m]`` for
   the whole population (Manski 1989). ``m`` itself is unknown, because the missing
   companies' posting counts are unknown; it is imputed by giving each missing company the
   mean posting count of the covered companies in its stratum (overall mean for an empty
   stratum), and the bounds are also given for ``m`` halved and doubled.

A **leave-one-company-out** range shows how much a single covered company (a conglomerate
with non-pharma postings, a plasma-centre operator) moves the observed number.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pandas as pd

REGIONS = {
    "USA": "US", "Canada": "US",
    "Japan": "Japan",
    "China": "China / India", "India": "China / India",
}
TIERS = ((1, 10, "rank 1-10"), (11, 25, "rank 11-25"), (26, 50, "rank 26-50"))


def region_of(hq_country: str | None) -> str:
    return REGIONS.get(hq_country or "", "Europe / other")


def tier_of(rank: int | None) -> str:
    for lo, hi, label in TIERS:
        if rank is not None and lo <= rank <= hi:
            return label
    return TIERS[-1][2]


def company_frame(registry_rows: list[dict[str, Any]], open_counts: dict[str, int]) -> pd.DataFrame:
    """One row per registry company: stratum, whether it is covered (has open postings in the
    data), and its open-posting count."""
    rows = []
    for c in registry_rows:
        n = int(open_counts.get(c["slug"], 0))
        rows.append(
            {
                "company": c["slug"], "rank": c.get("rank"),
                "region": region_of(c.get("hq_country")), "tier": tier_of(c.get("rank")),
                "covered": n > 0, "open_postings": n,
            }
        )
    df = pd.DataFrame(rows)
    df["stratum"] = df["region"] + ", " + df["tier"]
    return df


def coverage_by_stratum(companies: pd.DataFrame) -> pd.DataFrame:
    g = companies.groupby("stratum", sort=True)
    out = pd.DataFrame(
        {
            "companies": g.size(),
            "covered": g["covered"].sum().astype(int),
            "open_postings": g["open_postings"].sum().astype(int),
        }
    ).reset_index()
    out["missing"] = out["companies"] - out["covered"]
    out["coverage"] = (out["covered"] / out["companies"]).round(3)
    out["weight"] = [
        round(n / k, 3) if k else None for n, k in zip(out["companies"], out["covered"], strict=True)
    ]
    return out[["stratum", "companies", "covered", "missing", "coverage", "open_postings", "weight"]]


def imputed_missing_share(companies: pd.DataFrame) -> float:
    """Share ``m`` of all top-50 open postings that is imputed to sit at missing companies."""
    covered = companies[companies["covered"]]
    if covered.empty:
        return 1.0
    overall = covered["open_postings"].mean()
    by_stratum = covered.groupby("stratum")["open_postings"].mean()
    missing = companies[~companies["covered"]]
    imputed = sum(float(by_stratum.get(s, overall)) for s in missing["stratum"])
    total = float(covered["open_postings"].sum()) + imputed
    return imputed / total if total else 0.0


def manski_bounds(p: float, m: float) -> tuple[float, float]:
    """Bounds on a population share given the covered share ``p`` and missing mass ``m``."""
    m = min(max(m, 0.0), 1.0)
    return p * (1 - m), p * (1 - m) + m


def poststratified_share(
    companies: pd.DataFrame, hits: pd.Series, totals: pd.Series
) -> tuple[float | None, list[str]]:
    """Share ``sum(w_c * hits_c) / sum(w_c * totals_c)`` with ``w_c = N_h / n_h``.
    Returns ``(estimate, strata that have no covered company)``."""
    table = coverage_by_stratum(companies).set_index("stratum")
    empty = sorted(table.index[table["covered"] == 0])
    covered = companies[companies["covered"]]
    w = covered["stratum"].map(table["weight"]).astype(float)
    num = float((w.to_numpy() * hits.reindex(covered["company"]).fillna(0).to_numpy()).sum())
    den = float((w.to_numpy() * totals.reindex(covered["company"]).fillna(0).to_numpy()).sum())
    return (num / den if den else None), empty


def bias_report(
    companies: pd.DataFrame,
    postings: pd.DataFrame,
    indicators: dict[str, Callable[[pd.DataFrame], pd.Series]],
) -> pd.DataFrame:
    """One row per headline share: observed, post-stratified, Manski bounds (for the imputed
    missing mass, half and double of it) and the leave-one-company-out range.

    ``postings``: open postings of covered companies with a ``company`` column;
    ``indicators``: name -> function returning a boolean Series over ``postings``.
    """
    m = imputed_missing_share(companies)
    totals = postings.groupby("company").size()
    rows = []
    for name, fn in indicators.items():
        flag = fn(postings).astype(bool)
        hits = flag.groupby(postings["company"]).sum()
        n_hit, n_all = int(flag.sum()), len(postings)
        p = n_hit / n_all if n_all else float("nan")
        post, empty = poststratified_share(companies, hits, totals)
        loo = []
        for company in totals.index:
            rest = n_all - int(totals[company])
            if rest:
                loo.append((n_hit - int(hits.get(company, 0))) / rest)
        lo, hi = manski_bounds(p, m)
        lo_half, hi_half = manski_bounds(p, m / 2)
        lo_dbl, hi_dbl = manski_bounds(p, min(1.0, 2 * m))
        rows.append(
            {
                "statistic": name, "postings": n_hit, "observed": round(p, 4),
                "poststratified": None if post is None else round(post, 4),
                "strata_without_data": "; ".join(empty),
                "missing_mass": round(m, 3),
                "bound_low": round(lo, 4), "bound_high": round(hi, 4),
                "bound_low_half_m": round(lo_half, 4), "bound_high_half_m": round(hi_half, 4),
                "bound_low_double_m": round(lo_dbl, 4), "bound_high_double_m": round(hi_dbl, 4),
                "loo_min": round(min(loo), 4) if loo else None,
                "loo_max": round(max(loo), 4) if loo else None,
            }
        )
    return pd.DataFrame(rows)
