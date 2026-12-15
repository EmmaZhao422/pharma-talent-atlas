"""Regression tests for the second review (docs/reviews/2026-12-14-round2.md).

Everything here is SYNTHETIC: small invented worlds that reproduce, in miniature, what the
first three real crawl days showed (a sitemap that stamps every URL with today's date, a
listing that drops a fifth of its live postings for a day, a locale switch that changes
every description, a duration estimate from six postings).
"""

from __future__ import annotations

import datetime as dt
import json

import pandas as pd
import pytest

from talent_atlas.analytics import detection, flows
from talent_atlas.crawl import CrawlSettings, crawl_company, plan_details
from talent_atlas.extract.scope import classify_segment, evergreen_reason
from talent_atlas.http import (
    BudgetExceeded,
    FakeTransport,
    Response,
    RunBudget,
    instant_client,
)
from talent_atlas.lifecycle.engine import CrawlDay, LifecycleConfig, build_lifecycle
from talent_atlas.models import CrawlStatus, Posting
from talent_atlas.registry import Company, Route
from talent_atlas.storage.snapshots import SnapshotStore

D0 = dt.date(2027, 3, 1)
C, P = CrawlStatus.COMPLETE, CrawlStatus.PARTIAL


def day(n: int) -> dt.date:
    return D0 + dt.timedelta(days=n)


def row(sid: str, *, desc: str = "h", url: str | None = None, posted: str | None = None) -> dict:
    return {
        "posting_key": f"co:jsonld:{sid}", "source_id": sid, "title": f"Scientist {sid}",
        "content_hash": f"{sid}|{desc}", "description_hash": desc, "locations": [],
        "apply_url": url or f"https://x.example/job/{sid}",
        "posted_date": posted, "posted_date_precision": "exact" if posted else "unknown",
    }


def crawl_days(presence: dict[int, list[str]], status: dict[int, CrawlStatus] | None = None) -> list[CrawlDay]:
    return [
        CrawlDay(day(t), "co", "jsonld", (status or {}).get(t, C), [row(s) for s in ids])
        for t, ids in sorted(presence.items())
    ]


def by_sid(result) -> dict[str, dict]:
    return {p["source_id"]: p for p in result.postings}


IDS = [f"j{i}" for i in range(100)]


# ------------------------------------------------------------------ mass-disappearance guard
def test_a_listing_that_drops_a_fifth_of_its_postings_for_a_day_closes_nothing():
    """What one real listing did on the third crawl day: 465 of 2,060 postings missing, 48
    of the previous day's missing ones back. Without the guard, one more bad day closes them."""
    dropped = IDS[:22]
    kept = IDS[22:]
    days = crawl_days({0: IDS, 1: IDS, 2: kept, 3: kept, 4: IDS})
    guarded = build_lifecycle(days)
    assert {p["status"] for p in guarded.postings} == {"open"}
    stream = guarded.streams[0]
    assert stream["n_vanish_guards"] == 1 and stream["last_vanish_guard"] == day(2)
    assert stream["n_returns"] == 22 and by_sid(guarded)[dropped[0]]["n_returns"] == 1
    unguarded = build_lifecycle(days, LifecycleConfig(vanish_guard_ratio=0))
    reopened = [p for p in unguarded.postings if p["n_spells"] == 2]
    assert len(reopened) == 22  # closed on day 2, "reopened" on day 4: 22 false closures


def test_a_real_mass_closure_is_confirmed_one_crawl_later_with_the_same_date_and_interval():
    kept = IDS[30:]
    days = crawl_days({0: IDS, 1: IDS, 2: kept, 3: kept, 4: kept})
    got = by_sid(build_lifecycle(days))
    plain = by_sid(build_lifecycle(days, LifecycleConfig(vanish_guard_ratio=0)))
    for sid in IDS[:30]:
        assert got[sid]["status"] == "closed" and got[sid]["closed_at"] == day(2)
        assert got[sid]["close_uncertainty_days"] == plain[sid]["close_uncertainty_days"] == 1
        assert got[sid]["exit_days"] == plain[sid]["exit_days"]
    # ... but it took one more crawl: after day 3 the guarded engine has closed nothing yet
    early = by_sid(build_lifecycle(days[:4]))
    assert early[IDS[0]]["status"] == "open" and early[IDS[0]]["pending_close"]
    assert by_sid(build_lifecycle(days[:4], LifecycleConfig(vanish_guard_ratio=0)))[IDS[0]]["status"] == "closed"


def test_the_guard_tolerates_several_days_of_ordinary_closures_after_a_gap():
    # 25% gone after a three-day gap is 8% a day: not a mass disappearance
    kept = IDS[25:]
    result = build_lifecycle(crawl_days({0: IDS, 1: IDS, 4: kept, 5: kept}))
    assert result.streams[0]["n_vanish_guards"] == 0
    assert by_sid(result)[IDS[0]]["status"] == "closed"


def test_small_drops_are_not_guarded():
    kept = IDS[8:]
    result = build_lifecycle(crawl_days({0: IDS, 1: kept, 2: kept}))
    assert result.streams[0]["n_vanish_guards"] == 0 and by_sid(result)[IDS[0]]["status"] == "closed"


# ------------------------------------------------------------------ page switch is not an edit
def test_a_description_that_changes_with_the_url_is_a_page_switch_not_an_edit():
    def d(t, **kw):
        return CrawlDay(day(t), "co", "jsonld", C, [row("a", **kw), row("b")])

    days = [
        d(0, desc="de", url="https://x.example/de/job/a"),
        d(1, desc="en", url="https://x.example/job/a"),  # the English page was read instead
        d(2, desc="en2", url="https://x.example/job/a"),  # same page, new text: a real edit
    ]
    result = build_lifecycle(days)
    kinds = [v["change_type"] for v in result.versions if v["posting_key"].endswith(":a")]
    assert kinds == ["initial", "page_switch", "edit"]
    a = by_sid(result)["a"]
    assert a["n_edits"] == 1 and a["n_page_switches"] == 1 and a["n_versions"] == 3


# ------------------------------------------------------------------ detection probability
def test_wilson_interval_matches_known_values():
    lo, hi = detection.wilson_interval(48, 1485)
    assert lo == pytest.approx(0.02447, abs=2e-5) and hi == pytest.approx(0.04259, abs=2e-5)
    assert detection.wilson_interval(0, 0) == (0.0, 1.0)
    lo, hi = detection.wilson_interval(0, 405)
    assert lo == 0.0 and hi == pytest.approx(0.0094, abs=2e-4)


def test_detection_rate_counts_only_postings_known_alive_on_both_sides():
    # day 1 is the interior complete crawl. j0..j4 are listed on days 0 and 2 but not on day 1
    # (missed while alive). j5..j9 leave for good after day 0: not known alive, not a miss.
    presence = {0: IDS, 1: IDS[10:], 2: IDS[:5] + IDS[10:]}
    det = detection.detection_by_stream(crawl_days(presence)).iloc[0]
    assert det["interior_days"] == 1 and det["known_alive"] == 95 and det["missed"] == 5
    assert det["detection_rate"] == pytest.approx(90 / 95, abs=1e-5)
    assert bool(det["unstable_listing"])  # 5.3% missed, at least 5 postings
    # bounds of the false-closure rate for N = 2: independent misses vs. persistent misses
    q = 5 / 95
    assert det["false_closures_per_day_independent"] == pytest.approx(95 * q * q, abs=1e-3)
    assert det["false_closures_per_day_persistent"] == pytest.approx(95 * q, abs=1e-3)


def test_detection_needs_an_interior_complete_crawl_and_ignores_partial_days():
    two = detection.detection_by_stream(crawl_days({0: IDS, 1: IDS[5:]})).iloc[0]
    assert two["interior_days"] == 0 and two["known_alive"] == 0 and pd.isna(two["detection_rate"])
    assert not two["unstable_listing"]
    partial = detection.detection_by_stream(crawl_days({0: IDS, 1: IDS[50:], 2: IDS}, {1: P})).iloc[0]
    assert partial["interior_days"] == 0 and partial["missed"] == 0  # a partial crawl may miss


def test_new_ids_with_an_older_employer_date_are_counted_as_late_discoveries():
    days = [
        CrawlDay(day(0), "co", "jsonld", C, [row("a")]),
        CrawlDay(day(1), "co", "jsonld", C, [
            row("a"), row("late", posted=(day(1) - dt.timedelta(days=40)).isoformat()),
            row("fresh", posted=day(1).isoformat()), row("nodate"),
        ]),
    ]
    det = detection.detection_by_stream(days).iloc[0]
    assert det["new_postings"] == 3 and det["new_with_older_posted_date"] == 1


def test_closure_sensitivity_is_monotone_in_n_and_counts_contradicted_closures():
    flicker = IDS[:6]  # missing on day 2 only
    gone = IDS[6:12]  # gone from day 3 on
    presence = {
        0: IDS, 1: IDS, 2: [i for i in IDS if i not in flicker],
        3: [i for i in IDS if i not in gone], 4: [i for i in IDS if i not in gone],
        5: [i for i in IDS if i not in gone],
    }
    sens = detection.closure_sensitivity(crawl_days(presence))
    all_rows = sens[(sens["company"] == "(all)") & sens["vanish_guard"]].set_index("close_after")
    assert list(all_rows["closed"]) == [12, 6, 6]  # N=1 also "closes" the six that flickered
    assert list(all_rows["reopened"]) == [6, 0, 0]
    assert all_rows.loc[1, "closed"] >= all_rows.loc[2, "closed"] >= all_rows.loc[3, "closed"]
    exposure = sum(len(v) for v in presence.values())
    assert all_rows.loc[2, "posting_days"] == exposure
    assert all_rows.loc[2, "closures_per_1000_posting_days"] == pytest.approx(6000 / exposure, abs=1e-3)
    assert set(sens["company"]) == {"co", "(all)"} and len(sens) == 12


def test_closure_flags_in_priority_order():
    base = {"company": "co", "ats": "jsonld", "status": "closed", "city": "Basel",
            "first_seen": day(0), "last_seen": day(3), "closed_at": day(4), "description_hash": "h"}
    postings = [
        {**base, "posting_key": "k-plain", "title": "QC Analyst"},
        {**base, "posting_key": "k-nodesc", "title": "Operator", "description_hash": None},
        {**base, "posting_key": "k-twin", "title": "Senior Scientist, Oncology"},
        {**base, "posting_key": "k-new", "title": "Senior Scientist - Oncology", "status": "open",
         "first_seen": day(5), "last_seen": day(9), "closed_at": None},
        {**base, "posting_key": "k-linked", "title": "Engineer"},
        {**base, "posting_key": "k-other", "company": "leaky", "title": "Planner"},
    ]
    flags = detection.closure_flags(postings, {"k-linked"}, {("leaky", "jsonld")})
    assert flags == {"k-plain": "none", "k-nodesc": "never_described", "k-twin": "relisted",
                     "k-linked": "relisted", "k-other": "unstable_listing"}
    assert set(flags.values()) <= set(detection.CLOSURE_FLAGS)


# ------------------------------------------------------------------ crawl: tokens and budgets
def _stub(sid: str, token: str | None, title: str = "t") -> Posting:
    p = Posting(company="c", ats="jsonld", source_id=sid, title=title,
                apply_url="https://x.example/" + sid, list_token=token)
    return p.model_copy(update={"list_hash": p.compute_list_hash()})


def test_a_sitemap_that_stamps_every_url_with_today_does_not_refetch_every_page():
    today = day(1)
    previous = {
        f"p{i}": _stub(f"p{i}", day(0).isoformat()).model_copy(
            update={"description_hash": "h", "detail_date": day(0)})
        for i in range(40)
    }
    stubs = [_stub(f"p{i}", today.isoformat()) for i in range(40)] + [_stub("new", today.isoformat())]
    notes: list[str] = []
    base, queue = plan_details(stubs, previous, today, refresh_days=14, notes=notes)
    assert queue == ["new"]  # the first version queued all 41, every day
    assert "volatile list token: 40 of 40" in notes[0]
    assert base["p0"].description_hash == "h" and base["p0"].list_token == today.isoformat()
    # the next day's comparison is against today's token, so nothing accumulates
    _, queue2 = plan_details(stubs, {k: v for k, v in base.items() if k != "new"}, today, 14)
    assert queue2 == ["new"]


def test_a_real_list_change_is_still_refetched_and_a_few_new_tokens_are_edits():
    today = day(1)
    previous = {
        f"p{i}": _stub(f"p{i}", "2027-02-01").model_copy(update={"description_hash": "h", "detail_date": day(0)})
        for i in range(40)
    }
    # three postings got a new lastmod (a few real edits), one got a new title as well
    stubs = [_stub(f"p{i}", "2027-03-02" if i < 3 else "2027-02-01") for i in range(39)]
    stubs.append(_stub("p39", "2027-03-02", title="new title"))
    notes: list[str] = []
    _, queue = plan_details(stubs, previous, today, refresh_days=14, notes=notes)
    assert queue == ["p0", "p1", "p2", "p39"] and notes == []
    # even on a regeneration day a posting whose title changed is refetched
    stubs = [_stub(f"p{i}", "2027-03-02") for i in range(39)] + [_stub("p39", "2027-03-02", title="new title")]
    _, queue = plan_details(stubs, previous, today, refresh_days=14)
    assert queue == ["p39"]


def test_stale_refreshes_are_spread_out():
    today = day(30)
    previous = {
        f"p{i}": _stub(f"p{i}", None).model_copy(update={"description_hash": "h", "detail_date": day(0)})
        for i in range(700)
    }
    _, queue = plan_details([_stub(f"p{i}", None) for i in range(700)], previous, today, refresh_days=14)
    assert len(queue) == 100  # 2 x 700 / 14, not all 700 on one day


class _Sitemap:
    """SYNTHETIC career site: sitemap + JSON-LD job pages."""

    def __init__(self, n: int) -> None:
        self.n = n

    def __call__(self, method, url, body):
        if url.endswith("/robots.txt"):
            return Response(404, url)
        if url.endswith("sitemap.xml"):
            xml = "".join(f"<url><loc>https://jobs.example/job/{i}</loc></url>" for i in range(self.n))
            return Response(200, url, {}, f"<urlset>{xml}</urlset>".encode())
        node = {"@type": "JobPosting", "title": "Scientist", "description": "<p>Assays.</p>"}
        return Response(200, url, {}, f'<script type="application/ld+json">{json.dumps(node)}</script>'.encode())


def _company(slug: str) -> Company:
    return Company(slug=slug, name=slug, routes=[Route(
        ats="jsonld", status="ok",
        config={"sitemaps": ["https://jobs.example/sitemap.xml"], "url_pattern": "/job/", "id_pattern": r"/job/(\d+)"},
    )])


def test_run_wide_request_budget_stops_the_run_and_records_what_was_not_crawled(tmp_path):
    store = SnapshotStore(tmp_path)
    budget = RunBudget(limit=14)
    settings = CrawlSettings(runner="test", run_budget=budget)
    transport = FakeTransport()
    transport.add_handler(_Sitemap(30))
    first = crawl_company(_company("first"), store, D0, transport, settings,
                          client=instant_client(transport, run_budget=budget))
    # robots.txt + sitemap + 12 detail pages; the enumeration itself was complete
    assert first.requests == 14 and first.status is CrawlStatus.COMPLETE and first.details_pending == 18
    assert any("run-wide request budget exhausted" in n for n in first.notes)
    assert budget.exhausted and budget.remaining == 0
    calls = len(transport.calls)
    second = crawl_company(_company("second"), store, D0, transport, settings)
    assert second.status is CrawlStatus.SKIPPED and len(transport.calls) == calls  # nothing sent
    assert "run-wide request budget" in second.notes[0]
    # a skipped day carries no information: nothing of "second" exists, nothing can close
    assert store.read_rows(D0, "second") == []
    client = instant_client(transport, run_budget=budget)
    with pytest.raises(BudgetExceeded):
        client.get("https://jobs.example/job/1")
    assert RunBudget().exhausted is False and RunBudget().remaining is None  # 0 = no cap


def test_crawl_notes_a_mass_disappearance_but_leaves_the_judgement_to_the_engine(tmp_path):
    store = SnapshotStore(tmp_path)
    site = _Sitemap(100)
    transport = FakeTransport()
    transport.add_handler(site)

    def run(date):
        return crawl_company(_company("co"), store, date, transport, CrawlSettings(runner="test"),
                             client=instant_client(transport))

    run(day(0))
    site.n = 75
    health = run(day(1))
    assert health.status is CrawlStatus.COMPLETE
    assert any(n.startswith("vanish guard: 25 of 100") for n in health.notes)


# ------------------------------------------------------------------ segment and evergreen rules
@pytest.mark.parametrize(
    ("company", "title", "department", "function", "expected"),
    [
        ("lilly", "Territory Manager", None, "commercial", "pharma"),
        ("csl", "Plasma Center Phlebotomist", None, "donor_center", "non_pharma"),
        ("jnj", "Key Account Manager", "MedTech Sales", "commercial", "non_pharma"),
        ("jnj", "Area Sales Manager - Ottava Surgical Robotics", None, "commercial", "non_pharma"),
        ("jnj", "Medical Science Liaison, Lymphoid & Myeloid Malignancies", None, "medical_affairs", "pharma"),
        ("jnj", "Senior Financial Analyst", "Finance", "corporate", "unclear"),
        ("abbott", "Medical Representative - Nutrition - Can Tho", None, "commercial", "non_pharma"),
        ("abbott", "EPD Product Flows Expert", None, "other", "pharma"),
        ("bayer", "Seed Technician", None, "other", "non_pharma"),
        ("bayer", "Senior Scientist - Drug Substance Process Chemistry", None, "research", "pharma"),
        ("merck-kgaa", "Megasys Technician (Boise, ID)", "Manufacturing", "cmc_manufacturing", "non_pharma"),
        ("merck-kgaa", "Medical Science Liaison, Oncology (m/w/d)", "Medical Affairs", "medical_affairs", "pharma"),
        ("bayer", None, None, None, "unclear"),
        ("abbott", "Stepdown Engineer", float("nan"), "other", "unclear"),  # "ep" needs a word boundary
    ],
)
def test_segment_rules(company, title, department, function, expected):
    assert classify_segment(company, title, department, function) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Future Opportunities | Medical Science Liaison | Join Our Talent Community", "title"),
        ("French Speakers Talent Community", "title"),
        ("Systems Administrator - expression of interest", "title"),
        ("Initiativbewerbung für unseren Standort Hamburg", "title"),
        ("Enterprise Account Manager(Pipeline)", "title"),
        ("Sr. Manager GRA Audits, Inspections and Compliance - Pipeline", "title"),
        ("Join our team", "title"),
        # a drug pipeline is not a talent pipeline
        ("Director I, Pipeline Market Access (PMAX) - Psychiatry", None),
        ("Global Transplant Medical Lead, Pipeline", None),
        ("AI/ML Automation Pipelines Intern", None),
        ("Senior Scientist, Oncology", None),
    ],
)
def test_evergreen_title_rule_and_its_traps(title, expected):
    assert evergreen_reason(title) == expected


def test_evergreen_by_age_needs_an_exact_employer_date_older_than_a_year():
    seen = dt.date(2026, 12, 14)
    assert evergreen_reason("Proces operator", "2021-01-28", "exact", seen) == "open_over_1y"
    assert evergreen_reason("Proces operator", "2026-06-01", "exact", seen) is None
    assert evergreen_reason("Proces operator", "2021-01-28", "at_or_before", seen) is None
    assert evergreen_reason("Proces operator", float("nan"), "exact", seen) is None
    assert evergreen_reason(None) is None


# ------------------------------------------------------------------ flow accounting
def test_daily_flows_keep_the_identity_and_split_out_what_deserves_a_discount():
    post = pd.DataFrame([
        # initial stock
        {"k": "a", "first_seen": day(0), "closed_at": day(1), "left_truncated": True, "closure_flag": "none"},
        {"k": "b", "first_seen": day(0), "closed_at": day(1), "left_truncated": True, "closure_flag": "never_described"},
        {"k": "c", "first_seen": day(0), "closed_at": None, "left_truncated": True, "closure_flag": None},
        # day 1: one fresh, one with an old employer date, one repost
        {"k": "d", "first_seen": day(1), "closed_at": None, "left_truncated": False, "closure_flag": None,
         "posted_date": day(1).isoformat(), "posted_date_precision": "exact"},
        {"k": "e", "first_seen": day(1), "closed_at": None, "left_truncated": False, "closure_flag": None,
         "posted_date": (day(1) - dt.timedelta(days=30)).isoformat(), "posted_date_precision": "exact"},
        {"k": "f", "first_seen": day(1), "closed_at": None, "left_truncated": False, "closure_flag": None,
         "repost_of": "x"},
    ]).assign(company="co")
    sf = flows.daily_stock_flow(post, day(2)).set_index("date")
    assert list(sf["baseline"]) == [True, False, False]
    d1 = sf.loc[day(1)]
    assert (d1["inflow"], d1["inflow_older_posted_date"], d1["inflow_reposts"]) == (3, 1, 1)
    assert (d1["outflow"], d1["outflow_flagged"]) == (2, 1)
    prev = 0
    for r in sf.itertuples():
        assert r.stock == prev + r.inflow + r.arrivals_truncated - r.outflow - r.dropped
        prev = r.stock
    assert sf.loc[day(0), "arrivals_truncated"] == 3 and sf.loc[day(2), "stock"] == 4


# ------------------------------------------------------------------ provenance
def test_atlas_trace_follows_one_posting_through_the_snapshots(tmp_path, capsys):
    from talent_atlas.cli import main

    store = SnapshotStore(tmp_path)
    site = _Sitemap(30)
    transport = FakeTransport()
    transport.add_handler(site)
    for t, n in ((0, 30), (1, 29), (2, 29)):
        site.n = n
        crawl_company(_company("co"), store, day(t), transport, CrawlSettings(runner="test"),
                      client=instant_client(transport))
    capsys.readouterr()
    assert main(["--data-dir", str(tmp_path), "trace", "co:jsonld:29"]) == 0
    out = capsys.readouterr().out
    assert "apply_url    https://jobs.example/job/29" in out
    listed = [line.split()[3] for line in out.splitlines() if line.startswith("2027-03-0")]
    assert listed == ["yes", "NO", "NO"]
    assert "status                   closed" in out and f"closed_at                {day(1)}" in out
    assert main(["--data-dir", str(tmp_path), "trace", "https://jobs.example/job/3"]) == 0
    assert main(["--data-dir", str(tmp_path), "trace", "nothing-like-this"]) == 1
    assert main(["--data-dir", str(tmp_path), "trace", "jobs.example/job/1", "--contains"]) == 1  # ambiguous
