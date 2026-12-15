"""Hiring velocity and open-inventory stock/flow decomposition.

Definitions (per company, per day ``t``):

* ``stock_t``   postings open at the end of day t: ``first_seen <= t`` and not yet closed
  (``closed_at`` is null or ``> t``);
* ``inflow_t``  postings first seen on day t, **excluding left-truncated ones** (their
  appearance on our first crawl is an artefact of when we started, not of hiring);
* ``outflow_t`` postings with ``closed_at == t``;
* ``dropped_t`` postings that left our view without an observed closure: censored by a
  route or identifier change, or stale. They leave the stock on the day after ``last_seen``.
  Without this term a company that switches route is counted twice from the switch on (the
  old stream's postings never close) and a gated company keeps its last stock forever.

* ``inflow_reposts_t``, ``inflow_older_posted_date_t``, ``outflow_flagged_t`` are *parts* of
  inflow and outflow that deserve a discount: new ids that the repost detector linked to an
  earlier posting; new ids whose employer-reported (exact) posting date is two or more days
  before the day we first saw them (the job was probably open and missing from the listing,
  or was re-listed); closures carrying a ``closure_flag`` other than ``none``.
* ``baseline`` marks the company's first crawl day: its whole stock arrives as
  ``arrivals_truncated`` and neither flow can be observed on it.

Accounting identity (tested): ``stock_t = stock_{t-1} + arrivals_t - outflow_t - dropped_t``
where ``arrivals`` additionally includes the left-truncated initial stock on its first day.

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

    ``postings`` needs: company, first_seen, closed_at, left_truncated; optionally status and
    last_seen (for ``dropped``).
    Returns columns: company, date, stock, inflow, outflow, arrivals_truncated, dropped.
    """
    cols = ["company", "date", "stock", "inflow", "outflow", "arrivals_truncated", "dropped",
            "inflow_reposts", "inflow_older_posted_date", "outflow_flagged", "baseline"]
    if postings.empty:
        return pd.DataFrame(columns=cols)
    have_status = {"status", "last_seen"} <= set(postings.columns)
    keep = ["company", "first_seen", "closed_at", "left_truncated"] + (["status", "last_seen"] if have_status else [])
    df = postings[keep].copy()
    df["first_seen"] = _to_dates(df["first_seen"])
    df["closed_at"] = _to_dates(df["closed_at"])
    df["dropped_at"] = pd.NaT
    if have_status:
        gone = df["status"].isin(["censored_route_change", "censored_id_change", "stale"])
        df.loc[gone, "dropped_at"] = _to_dates(df.loc[gone, "last_seen"]) + pd.Timedelta(days=1)
    df["dropped_at"] = pd.to_datetime(df["dropped_at"])
    lt_all = df["left_truncated"].astype(bool)
    df["_repost"] = postings["repost_of"].notna().to_numpy() if "repost_of" in postings else False
    df["_older"] = False
    if {"posted_date", "posted_date_precision"} <= set(postings.columns):
        posted = pd.to_datetime(postings["posted_date"], errors="coerce").dt.normalize()
        exact = (postings["posted_date_precision"] == "exact").to_numpy()
        df["_older"] = exact & ((df["first_seen"] - posted.to_numpy()).dt.days >= 2).fillna(False).to_numpy()
    df["_flagged"] = (
        (postings["closure_flag"].notna() & (postings["closure_flag"] != "none")).to_numpy()
        if "closure_flag" in postings else False
    )
    df["_repost"] = df["_repost"] & ~lt_all
    df["_older"] = df["_older"] & ~lt_all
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
        dropped = grp["dropped_at"].dropna().value_counts().reindex(days, fill_value=0)
        stock = (inflow + trunc - outflow - dropped).cumsum()
        reposts = grp.loc[grp["_repost"], "first_seen"].value_counts().reindex(days, fill_value=0)
        older = grp.loc[grp["_older"], "first_seen"].value_counts().reindex(days, fill_value=0)
        flagged = grp.loc[grp["_flagged"], "closed_at"].dropna().value_counts().reindex(days, fill_value=0)
        frames.append(
            pd.DataFrame(
                {
                    "company": company,
                    "date": days.date,
                    "stock": stock.to_numpy(dtype=int),
                    "inflow": inflow.to_numpy(dtype=int),
                    "outflow": outflow.to_numpy(dtype=int),
                    "arrivals_truncated": trunc.to_numpy(dtype=int),
                    "dropped": dropped.to_numpy(dtype=int),
                    "inflow_reposts": reposts.to_numpy(dtype=int),
                    "inflow_older_posted_date": older.to_numpy(dtype=int),
                    "outflow_flagged": flagged.to_numpy(dtype=int),
                    "baseline": days == days[0],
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
