"""Geographic hub concentration.

Each posting spreads one unit of weight evenly over its listed locations (fractional
counting, so a posting advertised in 5 cities does not count 5 times). For a company with
site shares ``s_1..s_k``::

    HHI = sum_i s_i^2            (1/k for an even spread, 1 for a single site)
    effective number of sites = 1 / HHI
"""

from __future__ import annotations

from typing import Any

import pandas as pd


def site_label(loc: dict[str, Any]) -> str:
    parts = [loc.get("city"), loc.get("region"), loc.get("country")]
    label = ", ".join(str(p) for p in parts if p)
    return label or str(loc.get("raw") or "unknown")


def site_weights(postings: pd.DataFrame) -> pd.DataFrame:
    """Explode postings into (company, site, country, weight) rows with fractional weights."""
    rows: list[dict[str, Any]] = []
    for company, key, locs in zip(
        postings["company"], postings["posting_key"], postings["locations"], strict=True
    ):
        locs = list(locs) if locs is not None else []
        if not locs:
            rows.append({"company": company, "posting_key": key, "site": "unknown",
                         "country": None, "weight": 1.0})
            continue
        w = 1.0 / len(locs)
        for loc in locs:
            rows.append({"company": company, "posting_key": key, "site": site_label(loc),
                         "country": loc.get("country"), "weight": w})
    return pd.DataFrame(rows, columns=["company", "posting_key", "site", "country", "weight"])


def hhi(shares: list[float] | pd.Series) -> float:
    """Herfindahl-Hirschman index of a share vector (shares are normalised to sum to 1)."""
    s = pd.Series(shares, dtype=float)
    total = s.sum()
    if total <= 0:
        return float("nan")
    s = s / total
    return float((s**2).sum())


def hub_concentration(postings: pd.DataFrame, top_n: int = 5) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return ``(per-company summary, per-site table)``.

    Summary columns: company, postings, n_sites, hhi, effective_sites, top_site,
    top_site_share, unknown_share. Postings with unknown location are excluded from the HHI
    and reported as ``unknown_share``.
    """
    weights = site_weights(postings)
    summaries = []
    sites = []
    for company, grp in weights.groupby("company", sort=True):
        total = grp["weight"].sum()
        known = grp[grp["site"] != "unknown"]
        by_site = known.groupby("site")["weight"].sum().sort_values(ascending=False)
        known_total = by_site.sum()
        shares = by_site / known_total if known_total > 0 else by_site
        h = hhi(by_site.tolist()) if known_total > 0 else float("nan")
        summaries.append(
            {
                "company": company,
                "postings": round(float(total), 2),
                "n_sites": len(by_site),
                "hhi": round(h, 4) if h == h else None,
                "effective_sites": round(1 / h, 2) if h == h and h > 0 else None,
                "top_site": by_site.index[0] if len(by_site) else None,
                "top_site_share": round(float(shares.iloc[0]), 4) if len(by_site) else None,
                "unknown_share": round(float(1 - known_total / total), 4) if total else None,
            }
        )
        country = known.groupby("site")["country"].first()
        for site, w in by_site.head(top_n).items():
            sites.append(
                {"company": company, "site": site, "country": country.get(site),
                 "postings": round(float(w), 2), "share": round(float(w / known_total), 4)}
            )
    return pd.DataFrame(summaries), pd.DataFrame(sites)
