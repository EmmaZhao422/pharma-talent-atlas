"""Crawl orchestration and git-scraping storage, driven by a SYNTHETIC in-memory ATS."""

from __future__ import annotations

import datetime as dt
import json

from talent_atlas.crawl import CrawlSettings, crawl_company, plan_details
from talent_atlas.http import FakeTransport, Response, instant_client
from talent_atlas.lifecycle import build_lifecycle
from talent_atlas.models import CrawlHealth, CrawlStatus, Posting
from talent_atlas.pipeline import load_crawl_days
from talent_atlas.registry import Company, Route
from talent_atlas.storage.snapshots import (
    DescriptionStore,
    FeatureStore,
    SnapshotStore,
    read_jsonl_gz,
)

D = dt.date(2026, 12, 12)
BASE = "https://api.smartrecruiters.com/v1/companies/Synthetic/postings"
COMPANY = Company(slug="synthetic", name="Synthetic Co",
                  routes=[Route(ats="smartrecruiters", config={"company_id": "Synthetic"}, status="ok")])


class SyntheticATS:
    """SYNTHETIC SmartRecruiters-shaped API with mutable state (not real data)."""

    def __init__(self, ids: list[str]) -> None:
        self.jobs = {i: {"title": f"Scientist {i}", "text": f"<p>Description of job {i}</p>"} for i in ids}
        self.mode = "ok"  # ok / gated / error / lie_total
        self.detail_calls: list[str] = []

    def __call__(self, method, url, body):
        if url.endswith("/robots.txt"):
            return Response(404, url)
        if self.mode == "gated":
            return Response(429, url, {"content-type": "text/html"}, b"<!DOCTYPE html><html>Security Check</html>")
        if self.mode == "error":
            return Response(500, url)
        if url.startswith(BASE + "?"):
            content = [{"id": i, "name": j["title"], "refNumber": f"R{i}",
                        "location": {"city": "Boston", "region": "MA", "country": "us"},
                        "releasedDate": "2026-12-01T00:00:00Z", "creator": {"name": "SHOULD NEVER BE STORED"}}
                       for i, j in self.jobs.items()]
            total = len(content) + (50 if self.mode == "lie_total" else 0)
            return Response(200, url, {}, json.dumps({"totalFound": total, "content": content}).encode())
        sid = url.rsplit("/", 1)[-1]
        self.detail_calls.append(sid)
        job = self.jobs[sid]
        payload = {"jobAd": {"sections": {"jobDescription": {"title": "Job", "text": job["text"]}}}}
        return Response(200, url, {}, json.dumps(payload).encode())


def crawl(store, ats, date, **settings):
    transport = FakeTransport()
    transport.add_handler(ats)
    cfg = CrawlSettings(runner="test", **settings)
    return crawl_company(COMPANY, store, date, transport, cfg, client=instant_client(transport))


def test_first_crawl_fetches_details_and_stores_text_once(tmp_path):
    store = SnapshotStore(tmp_path)
    ats = SyntheticATS(["1", "2", "3"])
    health = crawl(store, ats, D)
    assert health.status is CrawlStatus.COMPLETE and health.fetched == 3 and health.details_fetched == 3
    rows = store.read_rows(D, "synthetic")
    assert [r["source_id"] for r in rows] == ["1", "2", "3"]
    assert all(r["description_hash"] and "description" not in r for r in rows)  # light rows only
    assert "SHOULD NEVER BE STORED" not in store.snapshot_path(D, "synthetic").read_bytes().decode("latin1")
    texts = store.descriptions.load("synthetic")
    assert sorted(texts.values()) == [f"Job\n\nDescription of job {i}" for i in "123"]


def test_second_day_carries_forward_and_only_fetches_new_or_changed(tmp_path):
    store = SnapshotStore(tmp_path)
    ats = SyntheticATS(["1", "2", "3"])
    crawl(store, ats, D)
    ats.detail_calls.clear()
    ats.jobs["4"] = {"title": "Scientist 4", "text": "<p>new job</p>"}
    ats.jobs["2"]["title"] = "Senior Scientist 2"  # list-level change -> refetch
    del ats.jobs["3"]
    health = crawl(store, ats, D + dt.timedelta(days=1))
    assert sorted(ats.detail_calls) == ["2", "4"] and health.details_fetched == 2
    rows = {r["source_id"]: r for r in store.read_rows(D + dt.timedelta(days=1), "synthetic")}
    assert set(rows) == {"1", "2", "4"}
    assert rows["1"]["detail_date"] == D.isoformat()  # carried forward untouched
    assert rows["2"]["title"] == "Senior Scientist 2"
    # the unchanged description of job 1 is not stored a second time
    shards = sorted(p.name for p in (tmp_path / "descriptions" / "synthetic").glob("*.jsonl.gz"))
    assert len(shards) == 2
    day2 = read_jsonl_gz(tmp_path / "descriptions" / "synthetic" / shards[1])
    assert [r["text"] for r in day2] == ["Job\n\nnew job"]


def test_stale_details_are_refreshed_for_edit_detection(tmp_path):
    store = SnapshotStore(tmp_path)
    ats = SyntheticATS(["1"])
    crawl(store, ats, D)
    ats.jobs["1"]["text"] = "<p>edited description</p>"  # invisible in the list view
    ats.detail_calls.clear()
    crawl(store, ats, D + dt.timedelta(days=1), refresh_days=14)
    assert ats.detail_calls == []  # not yet stale
    crawl(store, ats, D + dt.timedelta(days=14), refresh_days=14)
    assert ats.detail_calls == ["1"]
    days = load_crawl_days(store)
    posting = build_lifecycle(days).postings[0]
    assert posting["n_edits"] == 1 and posting["n_versions"] == 2


def test_detail_budget_leaves_backlog_for_the_next_run(tmp_path):
    store = SnapshotStore(tmp_path)
    ats = SyntheticATS([str(i) for i in range(10)])
    h1 = crawl(store, ats, D, max_details=4)
    assert h1.status is CrawlStatus.COMPLETE and h1.details_fetched == 4 and h1.details_pending == 6
    h2 = crawl(store, ats, D + dt.timedelta(days=1), max_details=4)
    assert h2.details_fetched == 4 and h2.details_pending == 2
    # backfilled descriptions are not counted as edits
    assert all(p["n_edits"] == 0 for p in build_lifecycle(load_crawl_days(store)).postings)


def test_gated_crawl_writes_health_but_no_snapshot_and_closes_nothing(tmp_path):
    store = SnapshotStore(tmp_path)
    ats = SyntheticATS(["1", "2"])
    crawl(store, ats, D)
    ats.mode = "gated"
    for i in (1, 2, 3):
        health = crawl(store, ats, D + dt.timedelta(days=i))
        assert health.status is CrawlStatus.GATED and health.gated
        assert not store.snapshot_path(D + dt.timedelta(days=i), "synthetic").exists()
        assert "not working around it" in " ".join(health.notes)
    postings = build_lifecycle(load_crawl_days(store)).postings
    assert [p["status"] for p in postings] == ["open", "open"]


def test_server_errors_are_failed_not_empty(tmp_path):
    store = SnapshotStore(tmp_path)
    ats = SyntheticATS(["1"])
    ats.mode = "error"
    health = crawl(store, ats, D)
    assert health.status is CrawlStatus.FAILED and health.fetched == 0


def test_total_mismatch_makes_the_crawl_partial(tmp_path):
    store = SnapshotStore(tmp_path)
    ats = SyntheticATS([str(i) for i in range(30)])
    ats.mode = "lie_total"  # ATS says 80, we could only enumerate 30
    health = crawl(store, ats, D)
    assert health.status is CrawlStatus.PARTIAL and health.completeness == 0.375
    assert any("incomplete enumeration" in n for n in health.notes)


def test_drop_guard_flags_a_sudden_collapse(tmp_path):
    store = SnapshotStore(tmp_path)
    ats = SyntheticATS([str(i) for i in range(40)])
    crawl(store, ats, D)
    for i in range(5, 40):
        del ats.jobs[str(i)]
    h2 = crawl(store, ats, D + dt.timedelta(days=1))
    assert h2.status is CrawlStatus.PARTIAL and any("drop guard" in n for n in h2.notes)
    h3 = crawl(store, ats, D + dt.timedelta(days=2))  # confirmed by the next crawl
    assert h3.status is CrawlStatus.COMPLETE


def test_company_without_permitted_route_is_skipped_with_evidence(tmp_path):
    store = SnapshotStore(tmp_path)
    company = Company(slug="gated-co", name="Gated Co",
                      routes=[Route(ats="workday", config={"host": "h", "tenant": "t", "site": "s"}, status="gated")])
    transport = FakeTransport()
    health = crawl_company(company, store, D, transport, CrawlSettings(runner="test"))
    assert health.status is CrawlStatus.SKIPPED and transport.calls == []
    assert "no permitted route" in health.notes[0]


def test_plan_details_priority_order():
    def stub(sid, title="t"):
        p = Posting(company="c", ats="a", source_id=sid, title=title, apply_url="https://x/" + sid)
        return p.model_copy(update={"list_hash": p.compute_list_hash()})

    prev_ok = stub("ok").model_copy(update={"description_hash": "h", "detail_date": D - dt.timedelta(days=3)})
    prev_stale = stub("stale").model_copy(update={"description_hash": "h", "detail_date": D - dt.timedelta(days=30)})
    prev_nodesc = stub("nodesc")
    prev_changed = stub("changed", "old title").model_copy(update={"description_hash": "h", "detail_date": D})
    previous = {p.source_id: p for p in (prev_ok, prev_stale, prev_nodesc, prev_changed)}
    stubs = [stub("ok"), stub("stale"), stub("nodesc"), stub("changed", "new title"), stub("new")]
    base, queue = plan_details(stubs, previous, D, refresh_days=14)
    assert queue == ["changed", "new", "nodesc", "stale"]
    assert base["ok"].description_hash == "h" and base["changed"].title == "old title"


def test_snapshot_files_are_byte_deterministic(tmp_path):
    def write(root):
        store = SnapshotStore(root)
        posts = [Posting(company="c", ats="a", source_id=s, title="T", apply_url="https://x/" + s,
                         description="text " + s, description_hash="h" + s) for s in ("b", "a")]
        store.write(CrawlHealth(company="c", ats="a", crawl_date=D, status=CrawlStatus.COMPLETE,
                                started_at=dt.datetime(2026, 12, 12, tzinfo=dt.UTC)), posts)
        return store

    s1, s2 = write(tmp_path / "one"), write(tmp_path / "two")
    for rel in ("snapshots/2026-12-12/c.jsonl.gz", "descriptions/c/2026-12-12.jsonl.gz",
                "descriptions/c/index.txt", "snapshots/2026-12-12/c.meta.json"):
        assert (s1.data_dir / rel).read_bytes() == (s2.data_dir / rel).read_bytes()
    assert [r["source_id"] for r in s1.read_rows(D, "c")] == ["a", "b"]  # sorted by key


def test_better_crawl_of_the_same_day_is_never_overwritten_by_a_worse_one(tmp_path):
    store = SnapshotStore(tmp_path)
    good = CrawlHealth(company="c", ats="a", crawl_date=D, status=CrawlStatus.COMPLETE, fetched=1)
    post = Posting(company="c", ats="a", source_id="1", title="T", apply_url="https://x/1")
    assert store.write(good, [post]) is True
    gated = CrawlHealth(company="c", ats="a", crawl_date=D, status=CrawlStatus.GATED)
    assert store.write(gated, None) is False
    assert store.read_health(D, "c").status is CrawlStatus.COMPLETE and len(store.read_rows(D, "c")) == 1


def test_description_and_feature_stores_are_content_addressed(tmp_path):
    ds = DescriptionStore(tmp_path / "descriptions")
    assert ds.add("c", D, {"h1": "one", "h2": "two"}) == 2
    assert ds.add("c", D, {"h1": "one"}) == 0  # idempotent
    assert ds.add("c", D + dt.timedelta(days=1), {"h1": "one", "h3": "three"}) == 1
    assert ds.load("c") == {"h1": "one", "h2": "two", "h3": "three"}
    assert ds.known_hashes("c") == {"h1", "h2", "h3"}
    fs = FeatureStore(tmp_path / "features")
    row = {"description_hash": "h1", "extractor_version": "1", "min_years": 3}
    assert fs.add("c", D, {"h1": row}) == 1 and fs.add("c", D, {"h1": row}) == 0
    assert fs.add("c", D + dt.timedelta(days=1), {"h1": {**row, "extractor_version": "2"}}) == 1
    assert fs.load("c")["h1"]["extractor_version"] == "2"
