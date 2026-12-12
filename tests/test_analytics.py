"""Analytics against hand-computed examples (all inputs are tiny synthetic tables)."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd
import pytest

from talent_atlas.analytics import flows, geography, shifts, similarity, survival


# ---------------------------------------------------------------- Kaplan-Meier
def test_km_right_censoring_by_hand():
    # (exit, event): (1,1) (2,1) (2,0) (3,1) (4,0)
    # t=1: n=5,d=1 -> 0.8 ; t=2: n=4,d=1 -> 0.6 ; t=3: n=2,d=1 -> 0.3
    km = survival.kaplan_meier([1, 2, 2, 3, 4], [True, True, False, True, False])
    assert km.times.tolist() == [1, 2, 3]
    assert km.n_at_risk.tolist() == [5, 4, 2] and km.n_events.tolist() == [1, 1, 1]
    assert km.survival == pytest.approx([0.8, 0.6, 0.3])
    # Greenwood at t=1: S^2 * d/(n(n-d)) = 0.64 * 1/20
    assert km.std_err[0] == pytest.approx(math.sqrt(0.64 / 20))
    # at t=2: 0.36 * (1/20 + 1/12)
    assert km.std_err[1] == pytest.approx(math.sqrt(0.36 * (1 / 20 + 1 / 12)))
    assert km.median() == 3 and km.survival_at(0.5) == 1.0 and km.survival_at(2.5) == pytest.approx(0.6)
    assert np.all(km.ci_low <= km.survival) and np.all(km.survival <= km.ci_high)


def test_km_left_truncation_by_hand():
    # (entry, exit, event): A(0,2,1) B(0,5,0) C(3,4,1) D(1,6,1)
    # t=2: risk {A,B,D}=3, d=1 -> 2/3 ; t=4: risk {B,C,D}=3, d=1 -> 4/9 ; t=6: risk {D}=1 -> 0
    km = survival.kaplan_meier([2, 5, 4, 6], [True, False, True, True], entry=[0, 0, 3, 1])
    assert km.times.tolist() == [2, 4, 6]
    assert km.n_at_risk.tolist() == [3, 3, 1]
    assert km.survival == pytest.approx([2 / 3, 4 / 9, 0.0])


def test_ignoring_left_truncation_overstates_survival():
    """Simulation (seeded): durations ~ Exp(mean 30). We only see postings alive at day 0
    of observation (length-biased). The naive KM is biased upward; the truncation-aware
    estimate recovers the true median 30*ln2 = 20.8."""
    rng = np.random.default_rng(42)
    n = 20000
    start = rng.uniform(-200, 0, n)  # posted up to 200 days before observation starts
    dur = rng.exponential(30, n)
    alive = start + dur > 0
    entry = -start[alive]
    exit_ = dur[alive]
    event = np.ones(alive.sum(), dtype=bool)
    aware = survival.kaplan_meier(exit_, event, entry=entry).median()
    naive = survival.kaplan_meier(exit_, event).median()
    assert aware == pytest.approx(30 * math.log(2), rel=0.08)
    assert naive > 1.5 * aware


def test_km_drops_zero_exposure_rows_and_handles_no_events():
    km = survival.kaplan_meier([5, 5, 7], [False, False, False], entry=[5, 0, 0])
    assert km.n_subjects == 2 and km.n_events_total == 0 and km.median() is None
    assert km.survival_at(100) == 1.0


# ---------------------------------------------------------------- log-rank / Cox
def test_logrank_by_hand():
    # A: events at 1, 3 ; B: events at 2, 4
    # E_A = 1/2 + 1/3 + 1/2 = 4/3 ; V = 1/4 + 2/9 + 1/4 = 13/18 ; chi2 = (2/3)^2 / (13/18)
    res = survival.logrank_test([1, 3, 2, 4], [True] * 4, ["A", "A", "B", "B"])
    assert res.observed == {"A": 2.0, "B": 2.0}
    assert res.expected["A"] == pytest.approx(4 / 3)
    assert res.statistic == pytest.approx((2 / 3) ** 2 / (13 / 18))
    assert res.dof == 1 and 0.4 < res.p_value < 0.45


def test_logrank_detects_a_real_difference_and_respects_entry():
    rng = np.random.default_rng(0)
    fast, slow = rng.exponential(10, 300), rng.exponential(30, 300)
    res = survival.logrank_test(np.r_[fast, slow], np.ones(600, bool), ["fast"] * 300 + ["slow"] * 300)
    assert res.p_value < 1e-10
    same = survival.logrank_test(np.r_[fast, fast], np.ones(600, bool), ["a"] * 300 + ["b"] * 300,
                                 entry=np.zeros(600))
    assert same.statistic == pytest.approx(0.0, abs=1e-9)
    with pytest.raises(ValueError):
        survival.logrank_test([1, 2], [True, True], ["a", "a"])


def test_cox_recovers_a_known_hazard_ratio():
    rng = np.random.default_rng(1)
    n = 4000
    x = rng.integers(0, 2, n)
    t = rng.exponential(1.0 / np.exp(0.7 * x))  # true beta = 0.7
    censor = rng.exponential(3.0, n)
    res = survival.cox_ph(x.astype(float), np.minimum(t, censor), t <= censor)
    assert res.converged and res.coef[0] == pytest.approx(0.7, abs=0.1)
    assert res.hazard_ratio[0] == pytest.approx(math.exp(res.coef[0]))
    assert res.p_value[0] < 1e-6 and 0.02 < res.std_err[0] < 0.06


# ---------------------------------------------------------------- stock / flow
def _postings():
    d = lambda i: dt.date(2026, 1, 1) + dt.timedelta(days=i)  # noqa: E731
    rows = [
        # key, first_seen, closed_at, left_truncated, function, repost_of
        ("a", d(0), None, True, "research", None),
        ("b", d(0), d(2), True, "research", None),
        ("c", d(1), d(3), False, "quality", None),
        ("d", d(2), None, False, "research", None),
        ("e", d(8), None, False, "research", "x:b"),
    ]
    return pd.DataFrame(
        [{"posting_key": f"x:{k}", "company": "x", "first_seen": fs, "closed_at": ca,
          "left_truncated": lt, "function": fn, "repost_of": ro} for k, fs, ca, lt, fn, ro in rows]
    ), d


def test_daily_stock_flow_by_hand_and_identity():
    post, d = _postings()
    sf = flows.daily_stock_flow(post, end_date=d(4))
    assert sf["date"].tolist() == [d(i) for i in range(5)]
    assert sf["stock"].tolist() == [2, 3, 3, 2, 2]
    assert sf["inflow"].tolist() == [0, 1, 1, 0, 0]  # left-truncated arrivals are not inflow
    assert sf["outflow"].tolist() == [0, 0, 1, 1, 0]
    assert sf["arrivals_truncated"].tolist() == [2, 0, 0, 0, 0]
    stock = sf["stock"].to_numpy()
    delta = (sf["inflow"] + sf["arrivals_truncated"] - sf["outflow"]).to_numpy()
    assert stock[0] == delta[0] and np.array_equal(np.diff(stock), delta[1:])  # accounting identity


def test_weekly_velocity_excludes_truncated_and_reposts():
    post, _ = _postings()  # 2026-01-01 is a Thursday: week starts Mon 2025-12-29
    v = flows.weekly_velocity(post, ["company", "function"])
    assert v.to_dict("records") == [
        {"week": dt.date(2025, 12, 29), "company": "x", "function": "quality", "new_postings": 1},
        {"week": dt.date(2025, 12, 29), "company": "x", "function": "research", "new_postings": 1},
    ]
    with_reposts = flows.weekly_velocity(post, ["company"], dedupe_reposts=False)
    assert with_reposts["new_postings"].tolist() == [2, 1]
    closures = flows.weekly_closures(post, ["company"])
    assert closures["closed_postings"].tolist() == [2]


def test_turnover_littles_law():
    sf = pd.DataFrame({"company": "x", "date": pd.date_range("2026-01-01", periods=4).date,
                       "stock": [10, 10, 10, 10], "inflow": [2, 2, 2, 2], "outflow": [2, 2, 2, 2],
                       "arrivals_truncated": [10, 0, 0, 0]})
    t = flows.turnover_summary(sf).iloc[0]
    assert t["implied_duration_days"] == 5.0 and t["net_change"] == 0  # 10 open / 2 closing per day


# ---------------------------------------------------------------- geography
def test_hhi_by_hand():
    assert geography.hhi([0.5, 0.3, 0.2]) == pytest.approx(0.38)
    assert geography.hhi([5, 5, 5, 5]) == pytest.approx(0.25)  # normalised: 4 equal sites
    assert geography.hhi([7]) == 1.0 and math.isnan(geography.hhi([]))


def test_hub_concentration_fractional_counting():
    boston = {"raw": "Boston, MA", "city": "Boston", "region": "MA", "country": "US"}
    basel = {"raw": "Basel, Switzerland", "city": "Basel", "region": None, "country": "CH"}
    post = pd.DataFrame({
        "company": ["x", "x", "x", "x"],
        "posting_key": ["1", "2", "3", "4"],
        "locations": [[boston], [boston], [boston, basel], []],  # 3 is split 50/50, 4 is unknown
    })
    summary, sites = geography.hub_concentration(post)
    s = summary.iloc[0]
    # known weight: Boston 2.5, Basel 0.5 -> shares 5/6, 1/6 -> HHI = 26/36
    assert s["hhi"] == pytest.approx(26 / 36, abs=1e-4) and s["n_sites"] == 2
    assert s["top_site"] == "Boston, MA, US" and s["top_site_share"] == pytest.approx(5 / 6, abs=1e-4)
    assert s["unknown_share"] == 0.25 and s["effective_sites"] == pytest.approx(36 / 26, abs=0.01)
    assert sites["site"].tolist() == ["Boston, MA, US", "Basel, CH"]


# ---------------------------------------------------------------- shifts
def test_benjamini_hochberg_by_hand():
    q = shifts.benjamini_hochberg([0.01, 0.04, 0.03, 0.20])
    assert q == pytest.approx([0.04, 0.16 / 3, 0.16 / 3, 0.20])
    assert shifts.benjamini_hochberg([]).size == 0
    assert shifts.benjamini_hochberg([0.5, 0.9]).max() <= 1.0


def test_poisson_rate_test_matches_exact_binomial():
    # 8 mentions in 100 recent postings vs 4 in 200 baseline: under H0 the recent count is
    # Binomial(12, 1/3). Two-sided p = sum of outcomes no more likely than k=8.
    t = shifts.poisson_rate_test(8, 100, 4, 200)
    pmf = [math.comb(12, k) * (1 / 3) ** k * (2 / 3) ** (12 - k) for k in range(13)]
    expected = sum(p for p in pmf if p <= pmf[8] * (1 + 1e-7))
    assert t.p_value == pytest.approx(expected, rel=1e-6)
    assert t.rate_recent == 0.08 and t.rate_baseline == 0.02
    assert t.rate_ratio == pytest.approx((8.5 / 100) / (4.5 / 200))
    assert t.z > 2
    assert shifts.poisson_rate_test(0, 50, 0, 50).p_value == 1.0
    with pytest.raises(ValueError):
        shifts.poisson_rate_test(1, 0, 1, 10)


def _shift_data(recent_hits: int):
    """SYNTHETIC: 60 baseline postings (3 mention 'adc'), 40 recent (``recent_hits`` mention it)."""
    start = dt.date(2026, 1, 1)
    post, hits = [], []
    for i in range(100):
        day = start + dt.timedelta(days=i if i < 60 else 60 + (i - 60) % 28)
        key = f"x:{i}"
        post.append({"posting_key": key, "company": "x", "first_seen": day, "left_truncated": False})
        if i < 3 or 60 <= i < 60 + recent_hits:
            hits.append({"posting_key": key, "facet": "modality", "concept_id": "adc"})
        hits.append({"posting_key": key, "facet": "skill", "concept_id": "gmp"})  # constant background
    return pd.DataFrame(post), pd.DataFrame(hits)


def test_shift_alert_fires_on_a_planted_shift_and_not_on_a_stable_rate():
    post, hits = _shift_data(recent_hits=16)
    out = shifts.shift_alerts(post, hits, recent_days=28, baseline_days=60)
    adc = out[(out["company"] == "x") & (out["concept_id"] == "adc")].iloc[0]
    assert (adc["k_recent"], adc["n_recent"], adc["k_baseline"], adc["n_baseline"]) == (16, 40, 3, 60)
    assert adc["direction"] == "up" and adc["alert"] and adc["q_value"] < 0.01
    gmp = out[(out["company"] == "x") & (out["concept_id"] == "gmp")].iloc[0]
    assert not gmp["alert"] and gmp["rate_ratio"] == pytest.approx(1.0, abs=0.02)
    assert set(out["company"]) == {"x", "(all)"}
    stable_post, stable_hits = _shift_data(recent_hits=2)
    stable = shifts.shift_alerts(stable_post, stable_hits, recent_days=28, baseline_days=60)
    assert not stable["alert"].any()


def test_demand_index_shares():
    post, hits = _shift_data(recent_hits=16)
    di = shifts.demand_index(post, hits, "modality", period="month")
    jan = di[di["period_start"] == dt.date(2026, 1, 1)].iloc[0]
    assert (jan["mentions"], jan["new_postings"]) == (3, 31) and jan["share"] == pytest.approx(3 / 31, abs=1e-4)
    with pytest.raises(ValueError):
        shifts.demand_index(post, hits, "modality", period="year")


# ---------------------------------------------------------------- similarity
def test_company_similarity_by_hand():
    post = pd.DataFrame({"posting_key": ["a1", "a2", "b1", "b2", "c1", "c2"],
                         "company": ["a", "a", "b", "b", "c", "c"]})
    hits = pd.DataFrame([
        ("a1", "skill", "x"), ("a2", "skill", "x"), ("a1", "skill", "y"),
        ("b1", "skill", "x"), ("b2", "skill", "x"), ("b1", "skill", "y"),
        ("c1", "skill", "z"), ("c2", "skill", "z"),
    ], columns=["posting_key", "facet", "concept_id"])
    m = similarity.company_concept_matrix(post, hits, facets=("skill",))
    assert m.loc["a"].tolist() == [1.0, 0.5, 0.0]
    sim = similarity.tfidf_cosine(m)
    assert sim.loc["a", "b"] == pytest.approx(1.0) and sim.loc["a", "c"] == pytest.approx(0.0)
    assert np.allclose(np.diag(sim), 1.0)
    near = similarity.nearest_companies(sim, k=1)
    assert near[near["company"] == "a"]["other"].tolist() == ["b"]


def test_tfidf_downweights_ubiquitous_concepts():
    m = pd.DataFrame({"skill:common": [1.0, 1.0, 1.0], "skill:rare_a": [1.0, 1.0, 0.0],
                      "skill:rare_c": [0.0, 0.0, 1.0]}, index=["a", "b", "c"])
    sim = similarity.tfidf_cosine(m)
    raw = m.to_numpy()
    raw_cos = raw[0] @ raw[2] / (np.linalg.norm(raw[0]) * np.linalg.norm(raw[2]))
    assert sim.loc["a", "c"] < raw_cos  # sharing only the ubiquitous concept counts for less


# ================================================================== coverage bias (review round 1)
def _bias_inputs():
    import pandas as pd

    from talent_atlas.analytics import coverage_bias as cb

    registry = [
        {"slug": "a", "rank": 1, "hq_country": "USA"}, {"slug": "b", "rank": 2, "hq_country": "USA"},
        {"slug": "c", "rank": 3, "hq_country": "Japan"}, {"slug": "d", "rank": 30, "hq_country": "Japan"},
        {"slug": "e", "rank": 31, "hq_country": "Germany"}, {"slug": "f", "rank": 32, "hq_country": "France"},
    ]
    # covered: a (100 postings, 40 R&D), c (50, 5), e (50, 25). missing: b, d, f
    postings = pd.DataFrame(
        {"company": ["a"] * 100 + ["c"] * 50 + ["e"] * 50,
         "is_rd": [True] * 40 + [False] * 60 + [True] * 5 + [False] * 45 + [True] * 25 + [False] * 25}
    )
    companies = cb.company_frame(registry, postings.groupby("company").size().to_dict())
    return cb, companies, postings


def test_coverage_bias_strata_and_missing_mass_by_hand():
    cb, companies, _ = _bias_inputs()
    table = cb.coverage_by_stratum(companies).set_index("stratum")
    assert table.loc["US, rank 1-10", ["companies", "covered", "weight"]].tolist() == [2, 1, 2.0]
    assert table.loc["Japan, rank 1-10", "weight"] == 1.0
    assert table.loc["Japan, rank 26-50", "covered"] == 0 and pd.isna(table.loc["Japan, rank 26-50", "weight"])
    assert table.loc["Europe / other, rank 26-50", "weight"] == 2.0
    # imputation: b gets a's 100; d (empty stratum) gets the overall mean 200/3; f gets e's 50
    m = cb.imputed_missing_share(companies)
    assert m == pytest.approx((100 + 200 / 3 + 50) / (200 + 100 + 200 / 3 + 50))


def test_poststratified_share_and_manski_bounds_by_hand():
    cb, companies, postings = _bias_inputs()
    report = cb.bias_report(companies, postings, {"rd": lambda p: p["is_rd"]}).iloc[0]
    assert report["observed"] == pytest.approx(70 / 200)  # 0.35
    # weights a=2, c=1, e=2: (2*40 + 5 + 2*25) / (2*100 + 50 + 2*50) = 135 / 350
    assert report["poststratified"] == pytest.approx(135 / 350, abs=1e-4)
    assert report["strata_without_data"] == "Japan, rank 26-50"
    m = report["missing_mass"]
    assert report["bound_low"] == pytest.approx(0.35 * (1 - m), abs=1e-3)
    assert report["bound_high"] == pytest.approx(0.35 * (1 - m) + m, abs=1e-3)
    assert report["bound_low"] < report["observed"] < report["bound_high"]
    assert report["bound_high_double_m"] > report["bound_high"] > report["bound_high_half_m"]
    # leave one out: without a 30/100, without c 65/150, without e 45/150
    assert (report["loo_min"], report["loo_max"]) == (pytest.approx(0.30), pytest.approx(65 / 150, abs=1e-4))
    assert cb.manski_bounds(0.5, 0.0) == (0.5, 0.5) and cb.manski_bounds(0.5, 1.0) == (0.0, 1.0)
