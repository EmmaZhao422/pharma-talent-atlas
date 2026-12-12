"""Hiring velocity and open-inventory stock/flow decomposition.

Definitions (per company, per day ``t``):

* ``stock_t``   postings open at the end of day t: ``first_seen <= t`` and not yet closed
  (``closed_at`` is null or ``> t``);
* ``inflow_t``  postings first seen on day t, **excluding left-truncated ones** (their
  appearance on our first crawl is an artefact of when we started, not of hiring);
* ``outflow_t`` postings with ``closed_at == t``.

Accounting identity (tested): ``stock_t = stock_{t-1} + arrivals_t - outflow_t`` where
``arrivals`` additionally includes the left-truncated initial stock on its first day.

Derived: ``turnover = outflow / mean stock`` per period and the steady-state implied mean
duration ``mean stock / mean daily outflow`` (Little's law), a cross-check on the
Kaplan-Meier estimate.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd


def _to_dates(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, errors="coerce").dt.normalize()


def daily_stock_flow(postings: pd.DataFrame, end_date: dt.date | None = None) -> pd.DataFrame:
    """Daily stock / inflow / outflow per company.

    ``postings`` needs: company, first_seen, closed_at, left_truncated.
    Returns columns: company, date, stock, inflow, outflow, arrivals_truncated.
    """
    cols = ["company", "date", "stock", "inflow", "outflow", "arrivals_truncated"]
    if postings.empty:
        return pd.DataFrame(columns=cols)
    df = postings[["company", "first_seen", "closed_at", "left_truncated"]].copy()
    df["first_seen"] = _to_dates(df["first_seen"])
    df["closed_at"] = _to_dates(df["closed_at"])
    last = pd.Timestamp(end_date) if end_date else max(
        df["first_seen"].max(), df["closed_at"].max() if df["closed_at"].notna().any() else df["first_seen"].max()
    )
    frames = []
    for company, grp in df.groupby("company", sort=True):
        days = pd.date_range(grp["first_seen"].min(), last, freq="D")
        lt = grp["left_truncated"].astype(bool)
        inflow = grp.loc[~lt, "first_seen"].value_counts().reindex(days, fill_value=0)
        trunc = grp.loc[lt, "first_seen"].value_counts().reindex(days, fill_value=0)
        outflow = grp["closed_at"].dropna().value_counts().reindex(days, fill_value=0)
        stock = (inflow + trunc - outflow).cumsum()
        frames.append(
            pd.DataFrame(
                {
                    "company": company,
                    "date": days.date,
                    "stock": stock.to_numpy(dtype=int),
                    "inflow": inflow.to_numpy(dtype=int),
                    "outflow": outflow.to_numpy(dtype=int),
                    "arrivals_truncated": trunc.to_numpy(dtype=int),
                }
            )
        )
    return pd.concat(frames, ignore_index=True)[cols]


def week_start(dates: pd.Series) -> pd.Series:
    """ISO week start (Monday) for each date."""
    d = pd.to_datetime(dates, errors="coerce")
    return (d - pd.to_timedelta(d.dt.day_of_week, unit="D")).dt.date


def weekly_velocity(
    postings: pd.DataFrame,
    by: list[str] | None = None,
    *,
    dedupe_reposts: bool = True,
) -> pd.DataFrame:
    """New postings per ISO week (hiring velocity), grouped by ``by`` columns.

    Left-truncated postings are excluded. With ``dedupe_reposts`` a posting that is a repost
    of an earlier one (``repost_of`` not null) is not counted as new demand.
    Returns: week, *by, new_postings.
    """
    by = by or ["company"]
    df = postings[~postings["left_truncated"].astype(bool)].copy()
    if dedupe_reposts and "repost_of" in df.columns:
        df = df[df["repost_of"].isna()]
    if df.empty:
        return pd.DataFrame(columns=["week", *by, "new_postings"])
    df["week"] = week_start(df["first_seen"])
    out = df.groupby(["week", *by], dropna=False).size().reset_index(name="new_postings")
    return out.sort_values(["week", *by]).reset_index(drop=True)


def weekly_closures(postings: pd.DataFrame, by: list[str] | None = None) -> pd.DataFrame:
    by = by or ["company"]
    df = postings[postings["closed_at"].notna()].copy()
    if df.empty:
        return pd.DataFrame(columns=["week", *by, "closed_postings"])
    df["week"] = week_start(df["closed_at"])
    out = df.groupby(["week", *by], dropna=False).size().reset_index(name="closed_postings")
    return out.sort_values(["week", *by]).reset_index(drop=True)


def turnover_summary(stock_flow: pd.DataFrame) -> pd.DataFrame:
    """Per-company turnover and Little's-law implied duration over the observed window."""
    rows = []
    for company, grp in stock_flow.groupby("company", sort=True):
        mean_stock = float(grp["stock"].mean())
        out_per_day = float(grp["outflow"].mean())
        in_per_day = float(grp["inflow"].mean())
        rows.append(
            {
                "company": company,
                "days": len(grp),
                "mean_stock": round(mean_stock, 2),
                "inflow_per_day": round(in_per_day, 3),
                "outflow_per_day": round(out_per_day, 3),
                "implied_duration_days": round(mean_stock / out_per_day, 1) if out_per_day > 0 else np.nan,
                "net_change": int(grp["stock"].iloc[-1] - grp["stock"].iloc[0]),
            }
        )
    return pd.DataFrame(rows)
