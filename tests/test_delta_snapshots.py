"""Delta-encoded snapshots: whatever is on disk (full file or delta chain), ``read_rows``
must return exactly the rows that were written, corruption must be detected, and the
lifecycle built from a delta store must equal the one built from a full store.
All data here is SYNTHETIC."""

from __future__ import annotations

import datetime as dt
import gzip
import json
import random

import pytest

from talent_atlas.lifecycle import build_lifecycle
from talent_atlas.models import CrawlHealth, CrawlStatus, Posting
from talent_atlas.pipeline import load_crawl_days
from talent_atlas.storage.snapshots import (
    FULL_EVERY_DAYS,
    SnapshotIntegrityError,
    SnapshotStore,
    apply_ops,
    diff_rows,
    read_jsonl_gz,
    rows_digest,
)

D0 = dt.date(2027, 3, 1)


def day(n: int) -> dt.date:
    return D0 + dt.timedelta(days=n)


def posting(sid: str, title: str = "Scientist", detail: dt.date | None = None, ats: str = "jsonld") -> Posting:
    return Posting(company="co", ats=ats, source_id=sid, title=title, apply_url=f"https://x.example/{sid}",
                   description_hash=f"h-{sid}", detail_date=detail or D0)


def health(date: dt.date, status: CrawlStatus = CrawlStatus.COMPLETE, ats: str = "jsonld") -> CrawlHealth:
    return CrawlHealth(company="co", ats=ats, crawl_date=date, status=status,
                       started_at=dt.datetime(2027, 3, 1, tzinfo=dt.UTC))


def evolve(rng: random.Random, world: dict[str, Posting], date: dt.date, next_id: list[int]) -> None:
    """One day of churn: ~3% leave, ~3% arrive, ~7% get a refreshed detail date, ~1% a new title."""
    for sid in list(world):
        u = rng.random()
        if u < 0.03:
            del world[sid]
        elif u < 0.10:
            world[sid] = world[sid].model_copy(update={"detail_date": date})
        elif u < 0.11:
            world[sid] = world[sid].model_copy(update={"title": world[sid].title + " II"})
    for _ in range(max(1, int(0.03 * len(world)))):
        next_id[0] += 1
        world[f"j{next_id[0]}"] = posting(f"j{next_id[0]}", detail=date)


def write_history(root, days: int = 30, deltas: bool = True, seed: int = 3, n: int = 300):
    rng = random.Random(seed)
    store = SnapshotStore(root, deltas=deltas)
    world = {f"j{i}": posting(f"j{i}") for i in range(n)}
    next_id = [n]
    truth = {}
    for t in range(days):
        if t:
            evolve(rng, world, day(t), next_id)
        if t in (9, 10):  # two gated days: no snapshot at all
            store.write(health(day(t), CrawlStatus.GATED), None)
            continue
        status = CrawlStatus.PARTIAL if t == 15 else CrawlStatus.COMPLETE
        posts = list(world.values()) if status is CrawlStatus.COMPLETE else list(world.values())[::2]
        store.write(health(day(t), status), posts)
        truth[t] = sorted((p.to_snapshot_row() for p in posts), key=lambda r: r["posting_key"])
    return store, truth


def test_diff_and_apply_roundtrip_by_hand():
    base = [{"posting_key": "a", "title": "A", "x": 1}, {"posting_key": "b", "title": "B", "x": 1},
            {"posting_key": "c", "title": "C", "x": 1}]
    rows = [{"posting_key": "a", "title": "A", "x": 2}, {"posting_key": "c", "title": "C", "x": 1},
            {"posting_key": "d", "title": "D", "x": 1}]
    ops = diff_rows(base, rows)
    assert ops == [
        {"op": "~", "k": "a", "set": {"x": 2}},
        {"op": "-", "k": "b"},
        {"op": "+", "row": {"posting_key": "d", "title": "D", "x": 1}},
    ]
    assert apply_ops(base, ops) == rows
    assert diff_rows(rows, rows) == []
    with pytest.raises(SnapshotIntegrityError):
        apply_ops(base, [{"op": "-", "k": "zzz"}])


def test_every_day_reads_back_exactly_and_most_days_are_deltas(tmp_path):
    store, truth = write_history(tmp_path, days=30)
    kinds = {t: store.storage_kind(day(t), "co") for t in range(30)}
    assert kinds[0] == "full" and kinds[9] is None and kinds[10] is None
    for t, rows in truth.items():
        assert store.read_rows(day(t), "co") == rows, f"day {t} ({kinds[t]})"
    # a fresh store object (cold cache) and reverse order give the same rows
    cold = SnapshotStore(tmp_path)
    for t in sorted(truth, reverse=True):
        assert cold.read_rows(day(t), "co") == truth[t]
    n_full = sum(1 for k in kinds.values() if k == "full")
    n_delta = sum(1 for k in kinds.values() if k == "delta")
    assert n_delta >= 18 and 4 <= n_full <= 8
    report = cold.verify()
    assert report["problems"] == [] and report["full"] == n_full and report["delta"] == n_delta


def test_a_full_snapshot_at_least_every_seven_days(tmp_path):
    store, truth = write_history(tmp_path, days=30)
    last_full = None
    for t in sorted(truth):
        if store.storage_kind(day(t), "co") == "full":
            last_full = t
        assert last_full is not None and t - last_full < FULL_EVERY_DAYS


def test_delta_store_is_several_times_smaller_and_gives_the_same_lifecycle(tmp_path):
    delta_store, _ = write_history(tmp_path / "delta", days=30, deltas=True)
    full_store, _ = write_history(tmp_path / "full", days=30, deltas=False)

    def size(store):
        return sum(p.stat().st_size for p in store.root.rglob("*.jsonl.gz"))

    assert size(full_store) > 3.0 * size(delta_store)
    a = build_lifecycle(load_crawl_days(delta_store))
    b = build_lifecycle(load_crawl_days(full_store))
    assert a.postings == b.postings and a.versions == b.versions and a.spells == b.spells
    assert any(p["status"] == "closed" for p in a.postings)


def test_files_are_byte_deterministic(tmp_path):
    s1, _ = write_history(tmp_path / "one", days=12)
    s2, _ = write_history(tmp_path / "two", days=12)
    files1 = sorted(p.relative_to(s1.root) for p in s1.root.rglob("*.jsonl.gz"))
    files2 = sorted(p.relative_to(s2.root) for p in s2.root.rglob("*.jsonl.gz"))
    assert files1 == files2 and len(files1) == 10
    for rel in files1:
        assert (s1.root / rel).read_bytes() == (s2.root / rel).read_bytes()


def test_tampering_with_a_base_or_a_delta_is_detected_not_silently_read(tmp_path):
    store, _truth = write_history(tmp_path, days=6)
    assert store.storage_kind(day(3), "co") == "delta"
    # 1. alter the full base (day 0): every delta that depends on it must refuse to load
    base_path = store.snapshot_path(day(0), "co")
    rows = read_jsonl_gz(base_path)
    rows[0]["title"] = "tampered"
    with gzip.open(base_path, "wt", encoding="utf-8") as fh:
        fh.write("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n")
    fresh = SnapshotStore(tmp_path)
    with pytest.raises(SnapshotIntegrityError, match="not the one this delta was written against"):
        fresh.read_rows(day(1), "co")
    assert fresh.verify()["problems"]
    # 2. delete a base: the chain is broken, loudly
    store2, _ = write_history(tmp_path / "b", days=6)
    store2.delta_path(day(2), "co").unlink()
    with pytest.raises(SnapshotIntegrityError, match="missing"):
        SnapshotStore(tmp_path / "b").read_rows(day(3), "co")
    # 3. a dropped operation inside a delta fails the row hash
    store3, _ = write_history(tmp_path / "c", days=6)
    path = store3.delta_path(day(1), "co")
    lines = read_jsonl_gz(path)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        fh.write("\n".join(json.dumps(x, sort_keys=True) for x in lines[:-1]) + "\n")
    with pytest.raises(SnapshotIntegrityError, match="do not match the stored hash"):
        SnapshotStore(tmp_path / "c").read_rows(day(1), "co")


def test_rerun_on_the_same_day_replaces_the_delta_cleanly(tmp_path):
    store = SnapshotStore(tmp_path)
    store.write(health(day(0)), [posting(f"j{i}") for i in range(50)])
    store.write(health(day(1)), [posting(f"j{i}") for i in range(1, 50)])
    assert store.storage_kind(day(1), "co") == "delta" and len(store.read_rows(day(1), "co")) == 49
    store.write(health(day(1)), [posting(f"j{i}") for i in range(2, 52)])  # second run, same day
    assert store.storage_kind(day(1), "co") == "delta" and len(store.read_rows(day(1), "co")) == 50
    # a gated third run does not replace a complete crawl; an explicit failure of a first run removes rows
    assert store.write(health(day(1), CrawlStatus.GATED), None) is False
    assert len(store.read_rows(day(1), "co")) == 50
    store.write(health(day(2), CrawlStatus.GATED), None)
    assert not store.has_snapshot(day(2), "co") and store.read_rows(day(2), "co") == []
    assert store.verify()["problems"] == []


def test_route_change_and_mass_change_fall_back_to_a_full_snapshot(tmp_path):
    store = SnapshotStore(tmp_path)
    store.write(health(day(0)), [posting(f"j{i}") for i in range(40)])
    store.write(health(day(1), ats="workday"), [posting(f"j{i}", ats="workday") for i in range(40)])
    assert store.storage_kind(day(1), "co") == "full"  # another route: never a delta across routes
    store.write(health(day(2), ats="workday"), [posting(f"n{i}", ats="workday") for i in range(40)])
    assert store.storage_kind(day(2), "co") == "full"  # everything changed: a delta would be larger
    store.write(health(day(3), ats="workday"), [posting(f"n{i}", ats="workday") for i in range(39)])
    assert store.storage_kind(day(3), "co") == "delta"
    assert store.latest_rows_before("co", day(4), "workday")[0] == day(3)
    assert len(store.latest_rows_before("co", day(4), "workday")[1]) == 39
    assert store.latest_rows_before("co", day(4), "jsonld")[0] == day(0)


def test_committed_snapshots_verify():
    """The real data in this repository must always reconstruct."""
    from pathlib import Path

    repo_data = Path(__file__).resolve().parents[1] / "data"
    report = SnapshotStore(repo_data).verify()
    assert report["problems"] == [] and report["full"] + report["delta"] >= 35


def test_rows_digest_is_order_independent():
    rows = [{"posting_key": "b", "x": 1}, {"posting_key": "a", "x": 2}]
    assert rows_digest(rows) == rows_digest(list(reversed(rows)))
    assert rows_digest(rows) != rows_digest([{"posting_key": "b", "x": 1}, {"posting_key": "a", "x": 3}])
