"""Lifecycle engine edge cases. All inputs are tiny hand-built (synthetic) timelines."""

from __future__ import annotations

import datetime as dt

from talent_atlas.lifecycle.engine import CrawlDay, LifecycleConfig, build_lifecycle
from talent_atlas.models import CrawlStatus, Posting

C, P, F, G = CrawlStatus.COMPLETE, CrawlStatus.PARTIAL, CrawlStatus.FAILED, CrawlStatus.GATED
D0 = dt.date(2026, 1, 1)


def day(i: int) -> dt.date:
    return D0 + dt.timedelta(days=i)


def row(sid: str, title: str = "Scientist", desc: str | None = "d1", posted: str | None = None,
        precision: str = "exact", company: str = "acme", ats: str = "workday") -> dict:
    p = Posting(company=company, ats=ats, source_id=sid, title=title, apply_url="https://x.org/" + sid,
                description_hash=desc, posted_date=posted, posted_date_precision=precision if posted else "unknown")
    return p.to_snapshot_row()


def run(timeline: list[tuple[int, CrawlStatus, list[dict]]], close_after: int = 2, ats: str = "workday"):
    days = [CrawlDay(day(i), "acme", ats, status, rows) for i, status, rows in timeline]
    result = build_lifecycle(days, LifecycleConfig(close_after=close_after))
    return {p["source_id"]: p for p in result.postings}, result


def test_first_and_last_seen_and_open_status():
    posts, _ = run([(0, C, [row("a")]), (1, C, [row("a"), row("b")]), (2, C, [row("a"), row("b")])])
    assert posts["a"]["first_seen"] == day(0) and posts["a"]["last_seen"] == day(2)
    assert posts["a"]["status"] == "open" and posts["a"]["closed_at"] is None
    assert posts["a"]["left_truncated"] is True  # present at the first crawl
    assert posts["b"]["left_truncated"] is False and posts["b"]["first_seen"] == day(1)


def test_closed_only_after_n_consecutive_complete_crawls():
    posts, _ = run([(0, C, [row("a"), row("b")]), (1, C, [row("b")])])
    assert posts["a"]["status"] == "open" and posts["a"]["pending_close"] is True  # one miss: not closed
    posts, _ = run([(0, C, [row("a"), row("b")]), (1, C, [row("b")]), (2, C, [row("b")])])
    assert posts["a"]["status"] == "closed"
    assert posts["a"]["closed_at"] == day(1)  # date of the FIRST complete crawl without it
    assert posts["a"]["last_seen"] == day(0) and posts["a"]["close_uncertainty_days"] == 1
    assert posts["a"]["event"] is True


def test_missed_crawl_days_do_not_close_anything():
    # days 1-3: failed, gated, nothing at all. The posting is still there on day 5.
    posts, _ = run([(0, C, [row("a")]), (1, F, []), (2, G, []), (5, C, [row("a")])])
    assert posts["a"]["status"] == "open" and posts["a"]["n_spells"] == 1
    assert posts["a"]["last_seen"] == day(5)


def test_gated_and_failed_days_never_count_towards_closure():
    posts, _ = run([(0, C, [row("a")]), (1, G, []), (2, F, []), (3, G, []), (4, G, [])])
    assert posts["a"]["status"] == "open" and posts["a"]["pending_close"] is False


def test_partial_crawl_absence_is_not_evidence():
    # absent from two partial crawls: no closure, no pending miss
    posts, _ = run([(0, C, [row("a"), row("b")]), (1, P, [row("b")]), (2, P, [row("b")])])
    assert posts["a"]["status"] == "open" and posts["a"]["pending_close"] is False


def test_partial_crawls_neither_count_nor_reset_the_miss_counter():
    # complete miss, partial (absent), complete miss -> two complete misses -> closed at day 1
    posts, _ = run([(0, C, [row("a"), row("b")]), (1, C, [row("b")]), (2, P, [row("b")]), (3, C, [row("b")])])
    assert posts["a"]["status"] == "closed" and posts["a"]["closed_at"] == day(1)


def test_presence_in_partial_crawl_counts_and_resets_pending_close():
    posts, _ = run([(0, C, [row("a")]), (1, C, []), (2, P, [row("a")]), (3, C, [])])
    assert posts["a"]["status"] == "open"  # misses on day 1 and 3 are not consecutive
    assert posts["a"]["last_seen"] == day(2) and posts["a"]["pending_close"] is True


def test_close_uncertainty_grows_with_gaps_between_complete_crawls():
    posts, _ = run([(0, C, [row("a")]), (1, F, []), (2, F, []), (6, C, []), (7, C, [])])
    assert posts["a"]["closed_at"] == day(6) and posts["a"]["close_uncertainty_days"] == 6


def test_reappearance_after_closure_starts_a_new_spell():
    posts, result = run([(0, C, [row("a")]), (1, C, []), (2, C, []), (5, C, [row("a")]), (6, C, [row("a")])])
    assert posts["a"]["n_spells"] == 2 and posts["a"]["status"] == "open"
    spells = [s for s in result.spells if s["posting_key"].endswith(":a")]
    assert [(s["first_seen"], s["closed_at"]) for s in spells] == [(day(0), day(1)), (day(5), None)]


def test_edit_creates_a_new_version_with_changed_fields():
    posts, result = run([
        (0, C, [row("a", title="Scientist", desc="d1")]),
        (1, C, [row("a", title="Scientist", desc="d1")]),
        (2, C, [row("a", title="Senior Scientist", desc="d2")]),
    ])
    assert posts["a"]["n_versions"] == 2 and posts["a"]["n_edits"] == 1
    assert posts["a"]["title"] == "Senior Scientist"  # latest version wins
    v1, v2 = result.versions
    assert (v1["change_type"], v1["valid_from"], v1["valid_to"]) == ("initial", day(0), day(1))
    assert v2["change_type"] == "edit" and v2["valid_from"] == day(2)
    assert set(v2["changed_fields"].split(",")) == {"title", "description"}


def test_first_description_arrival_is_backfill_not_edit():
    posts, result = run([
        (0, C, [row("a", title="senior scientist", desc=None)]),  # sitemap stub
        (1, C, [row("a", title="Senior Scientist, Oncology", desc="d1")]),  # detail fetched
    ])
    assert posts["a"]["n_versions"] == 2 and posts["a"]["n_edits"] == 0
    assert result.versions[1]["change_type"] == "backfill"


def test_left_truncation_uses_ats_posted_date_as_origin():
    posts, _ = run([
        (0, C, [row("old", posted="2025-12-12"), row("unknown")]),
        (1, C, [row("old", posted="2025-12-12"), row("unknown"), row("new", posted="2026-01-02")]),
        (2, C, [row("unknown"), row("new", posted="2026-01-02")]),
        (3, C, [row("unknown"), row("new", posted="2026-01-02")]),
    ])
    old = posts["old"]  # open 20 days before our first crawl, closed at day 2
    assert old["left_truncated"] and old["origin_known"]
    assert (old["entry_days"], old["exit_days"], old["event"]) == (20, 22, True)
    unknown = posts["unknown"]  # already open, no posting date: origin unknown
    assert unknown["left_truncated"] and unknown["origin_known"] is False
    new = posts["new"]  # right-censored at last_seen
    assert (new["left_truncated"], new["entry_days"], new["exit_days"], new["event"]) == (False, 0, 2, False)


def test_relative_30_plus_days_is_not_a_trustworthy_origin():
    posts, _ = run([(0, C, [row("a", posted="2025-12-02", precision="at_or_before")])])
    assert posts["a"]["origin_known"] is False and posts["a"]["start_date"] == day(0)


def test_no_complete_baseline_means_left_truncated():
    # first crawl was partial: postings first seen on day 1 may have been missed on day 0
    posts, _ = run([(0, P, [row("a")]), (1, C, [row("a"), row("b")]), (2, C, [row("a"), row("b"), row("c")])])
    assert posts["b"]["left_truncated"] is True and posts["c"]["left_truncated"] is False


def test_open_uncertainty_after_a_gap():
    posts, _ = run([(0, C, [row("a")]), (1, F, []), (2, F, []), (3, C, [row("a"), row("b")])])
    assert posts["b"]["open_uncertainty_days"] == 3  # opened some time in the 3 days since day 0


def test_posted_date_bump_is_counted_not_treated_as_new_posting():
    posts, _ = run([
        (0, C, [row("a", posted="2025-12-20")]),
        (1, C, [row("a", posted="2025-12-20")]),
        (2, C, [row("a", posted="2026-01-03")]),  # ATS "refreshed" the date
    ])
    assert posts["a"]["n_date_bumps"] == 1 and posts["a"]["posted_date"] == "2025-12-20"
    assert posts["a"]["n_versions"] == 1


def test_route_change_censors_instead_of_closing():
    days = [
        CrawlDay(day(0), "acme", "workday", C, [row("a")]),
        CrawlDay(day(1), "acme", "workday", C, [row("a")]),
        CrawlDay(day(2), "acme", "jsonld", C, [row("x", ats="jsonld")]),
        CrawlDay(day(3), "acme", "jsonld", C, [row("x", ats="jsonld")]),
        CrawlDay(day(4), "acme", "jsonld", C, [row("x", ats="jsonld")]),
    ]
    result = build_lifecycle(days)
    posts = {p["source_id"]: p for p in result.postings}
    assert posts["a"]["status"] == "censored_route_change" and posts["a"]["event"] is False
    assert posts["x"]["status"] == "open"
    active = {(s["company"], s["ats"]): s["active_route"] for s in result.streams}
    assert active == {("acme", "workday"): False, ("acme", "jsonld"): True}


def test_engine_is_deterministic_and_order_independent():
    timeline = [(0, C, [row("a"), row("b")]), (1, C, [row("b")]), (2, P, [row("b")]), (3, C, [row("b"), row("c")])]
    days = [CrawlDay(day(i), "acme", "workday", s, r) for i, s, r in timeline]
    a = build_lifecycle(days)
    b = build_lifecycle(list(reversed(days)))
    assert a.postings == b.postings and a.versions == b.versions and a.spells == b.spells


def test_close_after_one_is_configurable():
    posts, _ = run([(0, C, [row("a")]), (1, C, [])], close_after=1)
    assert posts["a"]["status"] == "closed" and posts["a"]["closed_at"] == day(1)
