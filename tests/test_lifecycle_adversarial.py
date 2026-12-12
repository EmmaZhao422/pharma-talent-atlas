"""Adversarial simulation of the lifecycle engine against ground truth (review round 1).

Everything here is SYNTHETIC. A small "world" knows the truth about every posting (the day
it opened, the day it closed, days on which it was temporarily hidden, edits, id changes),
a crawl plan decides what the crawler gets to see on each day (complete / partial / missed /
gated / failed), and the engine's output is compared with the truth:

* no false closures, ever (the property everything else rests on);
* every reported closure interval ``(last_seen, closed_at]`` contains the true closing day;
* durations are exact under daily complete crawls and have bounded, near-zero-mean error
  under crawl gaps;
* left truncation, right censoring, route changes, id-scheme changes, flicker, edits and
  reposts are classified as designed;
* Kaplan-Meier with delayed entry recovers a known survival function end to end, and the
  estimator and the log-rank test agree with hand computations.
"""

from __future__ import annotations

import datetime as dt
import math
import random
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import pytest

from talent_atlas.analytics import flows, survival
from talent_atlas.lifecycle import build_lifecycle
from talent_atlas.lifecycle.engine import CrawlDay, LifecycleConfig
from talent_atlas.lifecycle.reposts import detect_reposts
from talent_atlas.models import CrawlStatus

DAY0 = dt.date(2027, 1, 1)
C, P, G, F = CrawlStatus.COMPLETE, CrawlStatus.PARTIAL, CrawlStatus.GATED, CrawlStatus.FAILED


def d(n: int) -> dt.date:
    return DAY0 + dt.timedelta(days=n)


@dataclass
class TruePosting:
    """Ground truth for one posting. Present on days ``open_day <= t < close_day``."""

    sid: str
    open_day: int
    close_day: int | None = None  # first day on which it is gone; None = still open
    hidden: set[int] = field(default_factory=set)  # temporarily missing from the site
    edits: dict[int, str] = field(default_factory=dict)  # day -> new description hash
    posted: int | None = None  # ATS-reported posting day (exact), if the site reports one
    title: str = "Scientist"

    def present(self, t: int) -> bool:
        return self.open_day <= t and (self.close_day is None or t < self.close_day) and t not in self.hidden

    def duration(self) -> int | None:
        return None if self.close_day is None else self.close_day - self.open_day


def row(company: str, ats: str, p: TruePosting, t: int) -> dict:
    desc = "h0"
    for day, h in sorted(p.edits.items()):
        if t >= day:
            desc = h
    return {
        "posting_key": f"{company}:{ats}:{p.sid}",
        "source_id": p.sid,
        "content_hash": f"{p.title}|{desc}",
        "title": p.title,
        "description_hash": desc,
        "locations": [{"raw": "Boston, MA", "city": "Boston", "region": "MA", "country": "US"}],
        "posted_date": d(p.posted).isoformat() if p.posted is not None else None,
        "posted_date_precision": "exact" if p.posted is not None else "unknown",
    }


def crawl_days(world, plan, *, company="co", ats="jsonld", rng=None, partial_share=0.5):
    """``plan``: {day: status}; days not in the plan were not crawled at all (missed)."""
    rng = rng or random.Random(0)
    out = []
    for t in sorted(plan):
        status = plan[t]
        rows = []
        if status in (C, P):
            rows = [row(company, ats, p, t) for p in world if p.present(t)]
            if status is P:
                rows = [r for r in rows if rng.random() < partial_share]
        out.append(CrawlDay(d(t), company, ats, status, rows))
    return out


def by_sid(result):
    return {p["source_id"]: p for p in result.postings}


def day_no(value) -> int | None:
    return None if value is None else (value - DAY0).days


def random_world(rng: random.Random, n: int, horizon: int, mean_duration: float = 12.0) -> list[TruePosting]:
    world = []
    for i in range(n):
        o = rng.randint(-30, horizon - 1)
        dur = 1 + int(rng.expovariate(1.0 / mean_duration))
        close = o + dur
        world.append(TruePosting(f"j{i}", o, close if close <= horizon + 5 else None))
    return world


def confirmable(p: TruePosting, plan: dict, close_after: int = 2) -> bool:
    """True if at least ``close_after`` complete crawls happened on or after the true closure."""
    return p.close_day is not None and sum(1 for t, s in plan.items() if s is C and t >= p.close_day) >= close_after


# --------------------------------------------------------------------------- the ideal case
def test_daily_complete_crawls_reproduce_the_truth_exactly():
    rng = random.Random(1)
    horizon = 60
    world = random_world(rng, 400, horizon)
    plan = dict.fromkeys(range(horizon), C)
    got = by_sid(build_lifecycle(crawl_days(world, plan)))
    seen = [p for p in world if any(p.present(t) for t in plan)]
    assert set(got) == {p.sid for p in seen}
    for p in seen:
        g = got[p.sid]
        first = max(p.open_day, 0)
        assert day_no(g["first_seen"]) == first
        assert g["left_truncated"] == (p.open_day <= 0)  # day 0 has no earlier baseline
        if confirmable(p, plan):
            assert g["status"] == "closed" and day_no(g["closed_at"]) == p.close_day
            assert g["close_uncertainty_days"] == 1
            if p.open_day > 0:
                assert g["exit_days"] == p.duration() and g["entry_days"] == 0 and g["event"] is True
        else:
            assert g["status"] == "open" and g["closed_at"] is None and g["event"] is False


# --------------------------------------------------------------------------- hostile crawl plans
def hostile_plan(rng: random.Random, horizon: int) -> dict:
    plan = {}
    for t in range(horizon):
        u = rng.random()
        if u < 0.50:
            plan[t] = C
        elif u < 0.68:
            plan[t] = P
        elif u < 0.78:
            plan[t] = G
        elif u < 0.84:
            plan[t] = F
        # else: no crawl at all that day
    plan[0] = C
    return plan


@pytest.mark.parametrize("seed", range(12))
def test_no_false_closures_and_truth_inside_every_closure_interval(seed):
    rng = random.Random(seed)
    horizon = 90
    world = random_world(rng, 300, horizon)
    plan = hostile_plan(rng, horizon)
    got = by_sid(build_lifecycle(crawl_days(world, plan, rng=rng)))
    truth = {p.sid: p for p in world}
    n_closed = 0
    for sid, g in got.items():
        p = truth[sid]
        assert day_no(g["first_seen"]) >= p.open_day
        last_seen = day_no(g["last_seen"])
        assert p.present(last_seen)
        if g["status"] == "closed":
            n_closed += 1
            # 1. it really closed; 2. the true closing day lies in (last_seen, closed_at]
            assert p.close_day is not None, f"{sid} was closed by the engine but is still open"
            assert last_seen < p.close_day <= day_no(g["closed_at"])
            assert plan[day_no(g["closed_at"])] is C  # closures are dated on complete crawls only
            assert g["close_uncertainty_days"] == day_no(g["closed_at"]) - last_seen
        else:
            assert g["closed_at"] is None and g["event"] is False
        if p.close_day is None:
            assert g["status"] != "closed"
    # the engine is not vacuous: whatever can be confirmed is confirmed
    should = [p for p in world if p.sid in got and confirmable(p, plan)]
    assert n_closed == len(should) > 50


def test_partial_gated_and_failed_days_alone_never_close_anything():
    world = [TruePosting(f"j{i}", -5, 3) for i in range(40)] + [TruePosting("stay", -5, None)]
    plan = {0: C, 1: C, 2: C} | {t: [P, G, F][t % 3] for t in range(3, 40)}
    got = by_sid(build_lifecycle(crawl_days(world, plan, partial_share=0.0)))
    assert all(g["status"] != "closed" for g in got.values())
    # one complete crawl is still not enough (close_after = 2) ...
    plan[40] = C
    got = by_sid(build_lifecycle(crawl_days(world, plan, partial_share=0.0)))
    assert all(g["status"] != "closed" for g in got.values())
    assert got["j0"]["pending_close"] is True
    # ... two are, and the closure is dated on the first of them with an honest interval
    plan[41] = C
    got = by_sid(build_lifecycle(crawl_days(world, plan, partial_share=0.0)))
    assert got["j0"]["status"] == "closed" and day_no(got["j0"]["closed_at"]) == 40
    assert got["j0"]["close_uncertainty_days"] == 38 and got["stay"]["status"] == "open"


def test_duration_error_under_crawl_gaps_is_bounded_and_midpoint_dating_is_nearly_unbiased():
    """Weekend-style gaps plus random outages. The engine cannot know the day of a closure
    inside a gap; the midpoint rule must make the *mean* error small, whereas dating every
    closure on the first crawl that misses it (the first version) is biased upward."""
    rng = random.Random(7)
    horizon = 200
    world = random_world(rng, 1500, horizon, mean_duration=25)
    plan = {t: C for t in range(horizon) if t % 7 not in (5, 6) and rng.random() > 0.1}
    plan[0] = C
    got = by_sid(build_lifecycle(crawl_days(world, plan), LifecycleConfig(max_open_gap_days=3)))
    truth = {p.sid: p for p in world}
    err_mid, err_upper = [], []
    for sid, g in got.items():
        p = truth[sid]
        if g["status"] != "closed" or g["left_truncated"]:
            continue
        true_exit = p.close_day - day_no(g["start_date"])  # same origin: isolates closure dating
        upper = day_no(g["closed_at"]) - day_no(g["start_date"])
        err_mid.append(g["exit_days"] - true_exit)
        err_upper.append(upper - true_exit)
        assert abs(g["exit_days"] - true_exit) <= (g["close_uncertainty_days"] - 1) / 2 + 1e-9
    assert len(err_mid) > 500
    assert np.mean(err_upper) > 0.4  # the first version's rule: systematically late
    assert abs(np.mean(err_mid)) < 0.15  # midpoint: centred
    assert np.mean(np.abs(err_mid)) < np.mean(np.abs(err_upper))


def test_first_seen_after_a_long_outage_is_truncated_not_counted_as_inflow():
    # complete crawls on days 0-4, a 20-day outage, complete crawls again from day 25
    world = [TruePosting("old", -3, None)] + [TruePosting(f"gap{i}", 6 + i, None) for i in range(15)]
    world += [TruePosting("after", 27, None)]
    plan = dict.fromkeys(list(range(5)) + list(range(25, 32)), C)
    result = build_lifecycle(crawl_days(world, plan))
    got = by_sid(result)
    for i in range(15):
        g = got[f"gap{i}"]
        assert day_no(g["first_seen"]) == 25 and g["open_uncertainty_days"] == 21
        assert g["left_truncated"] is True and g["origin_known"] is False
    assert got["after"]["left_truncated"] is False and got["after"]["open_uncertainty_days"] == 1
    post = pd.DataFrame(result.postings)
    weekly = flows.weekly_velocity(post)
    assert int(weekly["new_postings"].sum()) == 1  # only "after": no fake hiring wave on day 25


# --------------------------------------------------------------------------- flicker / re-open
def test_one_day_disappearance_is_not_a_closure_two_days_is_a_reopen():
    world = [
        TruePosting("blink", 1, None, hidden={10}),
        TruePosting("gone2", 1, None, hidden={10, 11}),
        TruePosting("steady", 1, None),
    ]
    plan = dict.fromkeys(range(20), C)
    result = build_lifecycle(crawl_days(world, plan))
    got = by_sid(result)
    assert got["blink"]["n_spells"] == 1 and got["blink"]["status"] == "open"
    assert got["blink"]["pending_close"] is False
    # absent on two consecutive complete crawls: closed on day 10, re-opened on day 12
    assert got["gone2"]["n_spells"] == 2 and got["gone2"]["status"] == "open"
    spells = [s for s in result.spells if s["posting_key"].endswith(":gone2")]
    assert [(day_no(s["first_seen"]), day_no(s["last_seen"]), day_no(s["closed_at"])) for s in spells] == [
        (1, 9, 10), (12, 19, None)]
    # a re-opened posting that is open at the end is censored, not an event
    assert got["gone2"]["event"] is False and got["gone2"]["exit_days"] == 18


def test_disappearance_seen_only_through_partial_crawls_never_closes():
    world = [TruePosting("blink", 1, None, hidden={10, 11, 12, 13})]
    plan = dict.fromkeys(range(20), C) | dict.fromkeys((10, 11, 12, 13), P)
    got = by_sid(build_lifecycle(crawl_days(world, plan, partial_share=1.0)))
    assert got["blink"]["n_spells"] == 1 and got["blink"]["status"] == "open"


# --------------------------------------------------------------------------- route / id changes
def test_route_switch_censors_the_old_stream_truncates_the_new_one_and_keeps_stock_honest():
    world = [TruePosting(f"j{i}", -5, None) for i in range(50)]
    old = crawl_days(world, dict.fromkeys(range(10), C), ats="jsonld")
    new = crawl_days(world, dict.fromkeys(range(10, 20), C), ats="workday")
    result = build_lifecycle(old + new)
    post = pd.DataFrame(result.postings)
    assert set(post.loc[post["ats"] == "jsonld", "status"]) == {"censored_route_change"}
    assert set(post.loc[post["ats"] == "workday", "status"]) == {"open"}
    assert post.loc[post["ats"] == "workday", "left_truncated"].all()
    assert not post["event"].any() and post["closed_at"].isna().all()
    assert flows.weekly_velocity(post).empty  # the switch is not a hiring wave
    stock = flows.daily_stock_flow(post, d(19)).set_index("date")["stock"]
    # 50 jobs exist throughout: the first version reported 100 from the switch day on
    assert set(stock.to_numpy()) == {50}
    sf = flows.daily_stock_flow(post, d(19))
    prev = sf["stock"].shift(1, fill_value=0)
    assert (sf["stock"] == prev + sf["inflow"] + sf["arrivals_truncated"] - sf["outflow"] - sf["dropped"]).all()


def test_id_scheme_change_inside_one_adapter_is_a_discontinuity_not_churn():
    """A careers site is re-platformed, both versions are read by the generic sitemap
    adapter, and every posting gets a new id overnight."""
    jobs = [TruePosting(f"old-{i}", -5, 10) for i in range(60)]
    jobs += [TruePosting(f"new-{i}", 10, None) for i in range(60)]
    jobs += [TruePosting("genuinely-new", 13, None)]
    plan = dict.fromkeys(range(20), C)
    result = build_lifecycle(crawl_days(jobs, plan))
    got = by_sid(result)
    for i in range(60):
        assert got[f"old-{i}"]["status"] == "censored_id_change" and got[f"old-{i}"]["closed_at"] is None
        assert got[f"new-{i}"]["left_truncated"] is True and got[f"new-{i}"]["status"] == "open"
    assert got["genuinely-new"]["left_truncated"] is False
    stream = result.streams[0]
    assert stream["n_discontinuities"] == 1 and day_no(stream["last_discontinuity"]) == 10
    post = pd.DataFrame(result.postings)
    assert int(flows.weekly_velocity(post)["new_postings"].sum()) == 1
    assert int(flows.daily_stock_flow(post, d(19))["outflow"].sum()) == 0
    stock = flows.daily_stock_flow(post, d(19)).set_index("date")["stock"]
    assert stock[d(9)] == 60 and stock[d(10)] == 60 and stock[d(19)] == 61


def test_mass_closure_without_replacement_is_not_mistaken_for_a_discontinuity():
    jobs = [TruePosting(f"j{i}", -5, 10) for i in range(60)] + [TruePosting(f"s{i}", -5, None) for i in range(5)]
    got = by_sid(build_lifecycle(crawl_days(jobs, dict.fromkeys(range(20), C))))
    assert all(got[f"j{i}"]["status"] == "closed" for i in range(60))
    assert all(got[f"s{i}"]["status"] == "open" for i in range(5))


def test_stream_that_stops_being_observed_goes_stale_instead_of_staying_open_forever():
    gated_co = [TruePosting(f"g{i}", -5, None) for i in range(10)]
    healthy = [TruePosting(f"h{i}", -5, None) for i in range(10)]
    days = crawl_days(gated_co, dict.fromkeys(range(5), C) | dict.fromkeys(range(5, 40), G), company="gated")
    days += crawl_days(healthy, dict.fromkeys(range(40), C), company="healthy")
    post = pd.DataFrame(build_lifecycle(days).postings)
    assert set(post.loc[post["company"] == "gated", "status"]) == {"stale"}
    assert set(post.loc[post["company"] == "healthy", "status"]) == {"open"}
    assert not post["event"].any()  # stale is censoring, not closure
    stock = flows.daily_stock_flow(post, d(39))
    assert stock[(stock["company"] == "gated") & (stock["date"] == d(39))]["stock"].item() == 0
    assert stock[(stock["company"] == "gated") & (stock["date"] == d(4))]["stock"].item() == 10


# --------------------------------------------------------------------------- edits and reposts
def test_description_edit_is_a_version_not_a_new_posting():
    world = [TruePosting("e", 1, 30, edits={8: "h1", 15: "h2"}), TruePosting("plain", 1, 30)]
    result = build_lifecycle(crawl_days(world, dict.fromkeys(range(40), C)))
    got = by_sid(result)
    assert len(result.postings) == 2
    assert got["e"]["n_versions"] == 3 and got["e"]["n_edits"] == 2 and got["plain"]["n_edits"] == 0
    assert got["e"]["exit_days"] == got["plain"]["exit_days"] == 29
    versions = [v for v in result.versions if v["posting_key"].endswith(":e")]
    assert [(day_no(v["valid_from"]), v["change_type"], v["changed_fields"]) for v in versions] == [
        (1, "initial", ""), (8, "edit", "description"), (15, "edit", "description")]


def test_repost_under_a_new_id_is_linked_and_not_counted_as_new_demand():
    text = ("We are looking for a scientist to develop radioligand therapies. You will design "
            "chelators, run radiolabelling with lutetium-177 and actinium-225, and characterise "
            "biodistribution in vivo together with the translational imaging group in Boston.")
    other = ("The quality control analyst performs release testing of sterile drug product, reviews "
             "batch records, investigates deviations and maintains laboratory equipment under GMP.")
    world = [
        TruePosting("orig", 1, 12, title="Scientist, Radiochemistry"),
        TruePosting("repost", 13, None, title="Scientist, Radiochemistry"),
        TruePosting("unrelated", 13, None, title="QC Analyst"),
    ]
    result = build_lifecycle(crawl_days(world, dict.fromkeys(range(25), C)))
    for p in result.postings:
        p["description_hash"] = "q" if p["source_id"] == "unrelated" else "r"
    links = detect_reposts(result.postings, {"r": text, "q": other})
    assert [(link["posting_key"], link["repost_of"]) for link in links] == [("co:jsonld:repost", "co:jsonld:orig")]
    post = pd.DataFrame(result.postings)
    post["repost_of"] = post["posting_key"].map({link["posting_key"]: link["repost_of"] for link in links})
    assert int(flows.weekly_velocity(post)["new_postings"].sum()) == 2  # orig + unrelated


# --------------------------------------------------------------------------- truncation + censoring -> KM
def test_left_truncation_and_right_censoring_end_to_end_recover_the_true_survival_curve():
    """Postings with geometric durations (daily closing hazard 4%) have been opening for a
    year before the crawler starts. The crawler watches 60 days. Through the engine and
    Kaplan-Meier with delayed entry the known survival function must come back; ignoring the
    truncation (entry = 0) must visibly overstate survival."""
    rng = random.Random(42)
    hazard = 0.04
    world = []
    for i in range(24000):  # about 4,700 of them are ever visible in the 60-day window
        o = rng.randint(-365, 59)
        dur = 1
        while rng.random() > hazard:
            dur += 1
        close = o + dur
        world.append(TruePosting(f"j{i}", o, close if close <= 59 else None, posted=o))
    plan = dict.fromkeys(range(60), C)
    post = pd.DataFrame(build_lifecycle(crawl_days(world, plan)).postings)
    assert post["left_truncated"].any() and (~post["event"]).any()
    usable = post[post["origin_known"] & (post["exit_days"] > post["entry_days"])]
    km = survival.kaplan_meier(usable["exit_days"], usable["event"], usable["entry_days"])
    naive = survival.kaplan_meier(usable["exit_days"], usable["event"])
    for t in (5, 10, 20, 30, 45):
        true_s = (1 - hazard) ** t
        assert km.survival_at(t) == pytest.approx(true_s, abs=0.03), t
    assert naive.survival_at(30) > (1 - hazard) ** 30 + 0.08  # length-biased: too optimistic
    true_median = math.ceil(math.log(0.5) / math.log(1 - hazard))
    assert abs(km.median() - true_median) <= 2
    # postings still open on the last day are censored at their last observation
    still_open = post[post["status"] == "open"]
    assert not still_open["event"].any()
    last = pd.to_datetime(still_open["last_seen"]).dt.date
    assert (last[~still_open["pending_close"]] == d(59)).all()
    # missed by the very last crawl only: one miss is not a closure, so it stays censored
    assert (last[still_open["pending_close"]] == d(58)).all() and still_open["pending_close"].any()


def test_truncated_postings_without_a_reported_date_stay_out_of_duration_analysis():
    world = [TruePosting(f"old{i}", -40, 20) for i in range(30)] + [TruePosting(f"new{i}", 5, 25) for i in range(30)]
    post = pd.DataFrame(build_lifecycle(crawl_days(world, dict.fromkeys(range(40), C))).postings)
    old = post[post["source_id"].str.startswith("old")]
    assert old["left_truncated"].all() and not old["origin_known"].any()
    usable = post[post["origin_known"]]
    km = survival.kaplan_meier(usable["exit_days"], usable["event"], usable["entry_days"])
    assert km.n_subjects == 30 and km.median() == 20  # the true duration of the "new" cohort


# --------------------------------------------------------------------------- hand computations
def test_kaplan_meier_with_delayed_entry_matches_a_hand_computation():
    #        entry exit event
    data = [(0, 3, 1),  # A
            (0, 5, 0),  # B  censored at 5
            (2, 4, 1),  # C  enters the risk set after t = 2
            (1, 6, 1),  # D
            (3, 7, 1),  # E  enters after t = 3
            (0, 2, 1)]  # F
    entry, exit_, event = zip(*data, strict=True)
    km = survival.kaplan_meier(exit_, event, entry)
    # risk set at t: entry < t <= exit
    # t=2: {A,B,D,F} n=4 d=1 -> 3/4          (C: 2<2 false, E: 3<2 false)
    # t=3: {A,B,C,D} n=4 d=1 -> 9/16         (E: 3<3 false)
    # t=4: {B,C,D,E} n=4 d=1 -> 27/64
    # t=6: {D,E}     n=2 d=1 -> 27/128       (B left at 5)
    # t=7: {E}       n=1 d=1 -> 0
    assert km.times.tolist() == [2, 3, 4, 6, 7]
    assert km.n_at_risk.tolist() == [4, 4, 4, 2, 1]
    assert km.n_events.tolist() == [1, 1, 1, 1, 1]
    assert km.survival.tolist() == pytest.approx([3 / 4, 9 / 16, 27 / 64, 27 / 128, 0.0])
    # Greenwood at t=4: S^2 * sum d/(n(n-d)) = (27/64)^2 * 3 * (1/12)
    assert km.std_err[2] == pytest.approx((27 / 64) * math.sqrt(3 / 12))
    assert km.median() == 4 and km.survival_at(5.5) == pytest.approx(27 / 64) and km.survival_at(1) == 1.0
    # without the entry times the early risk sets would be too large
    assert survival.kaplan_meier(exit_, event).n_at_risk.tolist() == [6, 5, 4, 2, 1]


def test_logrank_with_delayed_entry_matches_a_hand_computation():
    #          group entry exit event
    data = [("g1", 0, 2, 1), ("g1", 0, 4, 1), ("g1", 1, 6, 0),
            ("g2", 0, 3, 1), ("g2", 0, 5, 1), ("g2", 2, 7, 1)]
    groups, entry, exit_, event = zip(*data, strict=True)
    lr = survival.logrank_test(exit_, event, groups, entry)
    # t=2: n=5 (g2's late entrant not yet at risk), n1=3, d=1 in g1 -> E1=3/5,  V=(1*4/(25*4))*3*2
    # t=3: n=5, n1=2, d=1 in g2                                     -> E1=2/5,  V=(1*4/(25*4))*2*3
    # t=4: n=4, n1=2, d=1 in g1                                     -> E1=1/2,  V=(1*3/(16*3))*2*2
    # t=5: n=3, n1=1, d=1 in g2                                     -> E1=1/3,  V=(1*2/(9*2))*1*2
    # t=7: n=1, n1=0                                                -> E1=0,    V=0
    e1 = 3 / 5 + 2 / 5 + 1 / 2 + 1 / 3
    v = 6 / 25 + 6 / 25 + 1 / 4 + 2 / 9
    assert lr.observed == {"g1": 2.0, "g2": 3.0}
    assert lr.expected["g1"] == pytest.approx(e1) and lr.expected["g2"] == pytest.approx(5 - e1)
    assert lr.statistic == pytest.approx((2 - e1) ** 2 / v)
    assert lr.dof == 1 and lr.p_value == pytest.approx(0.8644, abs=1e-3)
