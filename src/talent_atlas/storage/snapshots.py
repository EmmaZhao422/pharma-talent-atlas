"""Git-scraping storage layout.

::

    data/snapshots/YYYY-MM-DD/{company}.jsonl.gz        full snapshot: light posting rows
    data/snapshots/YYYY-MM-DD/{company}.delta.jsonl.gz  OR a delta against an earlier day
    data/snapshots/YYYY-MM-DD/{company}.meta.json       crawl-health record (always written)
    data/descriptions/{company}/YYYY-MM-DD.jsonl.gz     description text first seen that day
    data/descriptions/{company}/index.txt               one description hash per line (append-only)

Design rules:

* files are **write-once per day** and byte-deterministic (sorted rows, gzip mtime = 0), so
  re-running a stage is idempotent and git never stores a blob twice;
* description text (the bulk of the bytes) is stored once per content hash;
* a snapshot is only ever replaced by an equal-or-better crawl of the same day.

Delta-encoded snapshots
-----------------------
From one day to the next about 3% of a company's postings appear or disappear and about 7%
change one field (``detail_date`` on the 14-day refresh), yet the first version stored every
row every day: about 150 bytes per posting-day, 1.2 GB a year at today's coverage. A company
day is therefore stored as a **delta** against the company's previous stored day whenever
that is possible:

* line 1 is a header: ``{"_delta": 1, "base_date", "base_sha256", "sha256", "n_rows"}``;
* then one operation per line: ``{"op": "+", "row": {...}}`` (new posting, or a row whose
  set of keys changed), ``{"op": "-", "k": posting_key}`` (gone), ``{"op": "~", "k":
  posting_key, "set": {field: value}}`` (changed fields only);
* a **full** snapshot is written instead when there is no earlier snapshot of the same
  route, when the last full one is ``FULL_EVERY_DAYS`` (7) or more days old, or when the
  delta would not be clearly smaller (more operations than half the rows).

Safety: both hashes are checked on every read (``SnapshotIntegrityError`` on a mismatch: a
delta never silently yields wrong rows), every delta is read back and compared right after
it is written (falling back to a full snapshot if that fails), chains are at most a week
long, and ``atlas verify-snapshots`` reconstructs every company-day (CI runs it before
committing). Reading is transparent: :meth:`SnapshotStore.read_rows` returns the same rows
whichever form is on disk.
"""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import io
import json
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from talent_atlas.models import CrawlHealth, CrawlStatus, Posting

_STATUS_RANK = {
    CrawlStatus.COMPLETE: 4,
    CrawlStatus.PARTIAL: 3,
    CrawlStatus.GATED: 1,
    CrawlStatus.FAILED: 1,
    CrawlStatus.SKIPPED: 0,
}


FULL_EVERY_DAYS = 7  # a full snapshot at least this often per company; deltas in between
MAX_DELTA_SHARE = 0.5  # more operations than this share of the rows: write a full snapshot


class SnapshotIntegrityError(RuntimeError):
    """A delta snapshot cannot be reconstructed (missing or altered base, hash mismatch)."""


def rows_digest(rows: list[dict[str, Any]]) -> str:
    """SHA-256 over the canonical serialisation of snapshot rows (sorted by posting key)."""
    h = hashlib.sha256()
    for row in sorted(rows, key=lambda r: r["posting_key"]):
        h.update(json.dumps(row, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def diff_rows(base: list[dict[str, Any]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Operations that turn ``base`` into ``rows`` (deterministic order: by posting key)."""
    old = {r["posting_key"]: r for r in base}
    new = {r["posting_key"]: r for r in rows}
    ops: list[dict[str, Any]] = []
    for key in sorted(old.keys() | new.keys()):
        a, b = old.get(key), new.get(key)
        if b is None:
            ops.append({"op": "-", "k": key})
        elif a is None or a.keys() != b.keys():
            ops.append({"op": "+", "row": b})
        elif a != b:
            ops.append({"op": "~", "k": key, "set": {f: v for f, v in b.items() if a[f] != v}})
    return ops


def apply_ops(base: list[dict[str, Any]], ops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key = {r["posting_key"]: r for r in base}
    for op in ops:
        kind = op.get("op")
        if kind == "-":
            if op["k"] not in by_key:
                raise SnapshotIntegrityError(f"delta removes unknown posting {op['k']}")
            del by_key[op["k"]]
        elif kind == "+":
            by_key[op["row"]["posting_key"]] = op["row"]
        elif kind == "~":
            if op["k"] not in by_key:
                raise SnapshotIntegrityError(f"delta changes unknown posting {op['k']}")
            by_key[op["k"]] = {**by_key[op["k"]], **op["set"]}
        else:
            raise SnapshotIntegrityError(f"unknown delta operation {kind!r}")
    return sorted(by_key.values(), key=lambda r: r["posting_key"])


def write_jsonl_gz(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    """Write rows as gzip-compressed JSON lines, byte-deterministically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, filename="") as gz:
        for row in rows:
            gz.write(json.dumps(row, sort_keys=True, ensure_ascii=False).encode("utf-8"))
            gz.write(b"\n")
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(buf.getvalue())
    tmp.replace(path)


def read_jsonl_gz(path: Path) -> list[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


class SnapshotStore:
    """Reads and writes daily per-company snapshots under ``{data_dir}/snapshots``."""

    def __init__(self, data_dir: Path | str, *, deltas: bool = True) -> None:
        self.data_dir = Path(data_dir)
        self.root = self.data_dir / "snapshots"
        self.descriptions = DescriptionStore(self.data_dir / "descriptions")
        self.deltas = deltas  # False: always write full snapshots (the first version's layout)
        # the most recently read day per company: makes a sequential read of a delta chain O(1)
        self._last: dict[str, tuple[dt.date, list[dict[str, Any]]]] = {}

    # ------------------------------------------------------------------ paths
    def snapshot_path(self, date: dt.date, company: str) -> Path:
        """Path of the FULL snapshot file (it may not exist: see :meth:`has_snapshot`)."""
        return self.root / date.isoformat() / f"{company}.jsonl.gz"

    def delta_path(self, date: dt.date, company: str) -> Path:
        return self.root / date.isoformat() / f"{company}.delta.jsonl.gz"

    def meta_path(self, date: dt.date, company: str) -> Path:
        return self.root / date.isoformat() / f"{company}.meta.json"

    def has_snapshot(self, date: dt.date, company: str) -> bool:
        """True if rows are stored for this company-day, as a full snapshot or as a delta."""
        return self.snapshot_path(date, company).exists() or self.delta_path(date, company).exists()

    # ------------------------------------------------------------------ write
    def write(self, health: CrawlHealth, postings: list[Posting] | None) -> bool:
        """Persist one company-day. Returns False if an existing better crawl was kept."""
        existing = self.read_health(health.crawl_date, health.company)
        if existing is not None and _STATUS_RANK[existing.status] > _STATUS_RANK[health.status]:
            return False
        date, company = health.crawl_date, health.company
        snap, delta = self.snapshot_path(date, company), self.delta_path(date, company)
        self._last.pop(company, None)
        if postings is not None and health.status in (CrawlStatus.COMPLETE, CrawlStatus.PARTIAL):
            rows = sorted((p.to_snapshot_row() for p in postings), key=lambda r: r["posting_key"])
            self._write_rows(date, company, rows)
            new_desc = {
                p.description_hash: p.description
                for p in postings
                if p.description_hash and p.description is not None
            }
            self.descriptions.add(company, date, new_desc)
        else:
            for path in (snap, delta):
                if path.exists():
                    path.unlink()
        meta = self.meta_path(date, company)
        meta.parent.mkdir(parents=True, exist_ok=True)
        meta.write_text(
            json.dumps(health.model_dump(mode="json"), indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return True

    def _write_rows(self, date: dt.date, company: str, rows: list[dict[str, Any]]) -> str:
        """Store rows as a delta if that is possible and worthwhile, else in full.
        Returns ``"delta"`` or ``"full"``."""
        snap, delta = self.snapshot_path(date, company), self.delta_path(date, company)
        base = self._delta_base(date, company, rows) if self.deltas else None
        if base is not None:
            base_date, base_rows = base
            ops = diff_rows(base_rows, rows)
            if len(ops) <= MAX_DELTA_SHARE * max(len(rows), 1):
                header = {
                    "_delta": 1,
                    "base_date": base_date.isoformat(),
                    "base_sha256": rows_digest(base_rows),
                    "sha256": rows_digest(rows),
                    "n_rows": len(rows),
                }
                write_jsonl_gz(delta, [header, *ops])
                if snap.exists():
                    snap.unlink()
                try:  # read back what was just written before trusting it
                    ok = self._reconstruct(date, company) == rows
                except SnapshotIntegrityError:
                    ok = False
                if ok:
                    return "delta"
                delta.unlink()
        write_jsonl_gz(snap, rows)
        if delta.exists():
            delta.unlink()
        return "full"

    def _delta_base(
        self, date: dt.date, company: str, rows: list[dict[str, Any]]
    ) -> tuple[dt.date, list[dict[str, Any]]] | None:
        """The previous stored day of this company, if today's rows may be a delta on it."""
        prev = next((d for d in reversed(self.dates()) if d < date and self.has_snapshot(d, company)), None)
        if prev is None:
            return None
        # walk back to the last full snapshot: its age decides whether today is a full day
        anchor: dt.date | None = prev
        while anchor is not None and not self.snapshot_path(anchor, company).exists():
            anchor = self._delta_header_base(anchor, company)
        if anchor is None or (date - anchor).days >= FULL_EVERY_DAYS:
            return None
        try:
            base_rows = self.read_rows(prev, company)
        except SnapshotIntegrityError:
            return None
        ats_then = {r.get("ats") for r in base_rows}
        ats_now = {r.get("ats") for r in rows}
        if ats_then and ats_now and ats_then != ats_now:
            return None  # the company switched route: start a fresh full snapshot
        return prev, base_rows

    def _delta_header_base(self, date: dt.date, company: str) -> dt.date | None:
        path = self.delta_path(date, company)
        if not path.exists():
            return None
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            header = json.loads(fh.readline())
        return dt.date.fromisoformat(header["base_date"])

    def _reconstruct(self, date: dt.date, company: str) -> list[dict[str, Any]]:
        lines = read_jsonl_gz(self.delta_path(date, company))
        if not lines or lines[0].get("_delta") != 1:
            raise SnapshotIntegrityError(f"{self.delta_path(date, company)}: not a delta file")
        header, ops = lines[0], lines[1:]
        base_date = dt.date.fromisoformat(header["base_date"])
        if base_date >= date or not self.has_snapshot(base_date, company):
            raise SnapshotIntegrityError(
                f"{company} {date}: base snapshot of {base_date} is missing"
            )
        base_rows = self.read_rows(base_date, company)
        if rows_digest(base_rows) != header["base_sha256"]:
            raise SnapshotIntegrityError(
                f"{company} {date}: base snapshot of {base_date} is not the one this delta was written against"
            )
        rows = apply_ops(base_rows, ops)
        if len(rows) != header["n_rows"] or rows_digest(rows) != header["sha256"]:
            raise SnapshotIntegrityError(f"{company} {date}: reconstructed rows do not match the stored hash")
        return rows

    # ------------------------------------------------------------------ read
    def dates(self) -> list[dt.date]:
        if not self.root.exists():
            return []
        out = []
        for d in self.root.iterdir():
            try:
                out.append(dt.date.fromisoformat(d.name))
            except ValueError:
                continue
        return sorted(out)

    def companies_on(self, date: dt.date) -> list[str]:
        day = self.root / date.isoformat()
        return sorted(p.name[: -len(".meta.json")] for p in day.glob("*.meta.json"))

    def read_health(self, date: dt.date, company: str) -> CrawlHealth | None:
        path = self.meta_path(date, company)
        if not path.exists():
            return None
        return CrawlHealth.model_validate_json(path.read_text(encoding="utf-8"))

    def read_rows(self, date: dt.date, company: str) -> list[dict[str, Any]]:
        """Rows of one company-day, whichever way they are stored ([] if none are)."""
        last = self._last.get(company)
        if last is not None and last[0] == date:
            return last[1]
        path = self.snapshot_path(date, company)
        if path.exists():
            rows = read_jsonl_gz(path)
        elif self.delta_path(date, company).exists():
            rows = self._reconstruct(date, company)
        else:
            return []
        self._last[company] = (date, rows)
        return rows

    def storage_kind(self, date: dt.date, company: str) -> str | None:
        if self.snapshot_path(date, company).exists():
            return "full"
        return "delta" if self.delta_path(date, company).exists() else None

    def verify(self) -> dict[str, Any]:
        """Reconstruct every stored company-day. Returns counts and a list of problems."""
        report: dict[str, Any] = {"full": 0, "delta": 0, "rows": 0, "problems": []}
        for date in self.dates():
            for company in self.companies_on(date):
                kind = self.storage_kind(date, company)
                if kind is None:
                    continue
                if self.snapshot_path(date, company).exists() and self.delta_path(date, company).exists():
                    report["problems"].append(f"{company} {date}: both a full and a delta file exist")
                try:
                    rows = self.read_rows(date, company)
                except (SnapshotIntegrityError, ValueError, OSError, KeyError) as exc:
                    report["problems"].append(f"{company} {date}: {exc}")
                    continue
                report[kind] += 1
                report["rows"] += len(rows)
        return report

    def iter_health(self) -> Iterator[CrawlHealth]:
        for date in self.dates():
            for company in self.companies_on(date):
                health = self.read_health(date, company)
                if health is not None:
                    yield health

    def latest_rows_before(
        self, company: str, date: dt.date, ats: str | None = None
    ) -> tuple[dt.date | None, list[dict[str, Any]]]:
        """Most recent snapshot rows for ``company`` strictly before ``date`` (same route)."""
        for d in reversed(self.dates()):
            if d >= date or not self.has_snapshot(d, company):
                continue
            rows = self.read_rows(d, company)
            if ats is None or (rows and rows[0].get("ats") == ats):
                return d, rows
        return None, []


class DescriptionStore:
    """Content-addressed description text, sharded by company and first-seen date."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def _index_path(self, company: str) -> Path:
        return self.root / company / "index.txt"

    def known_hashes(self, company: str) -> set[str]:
        path = self._index_path(company)
        if not path.exists():
            return set()
        return {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}

    def add(self, company: str, date: dt.date, texts: dict[str, str]) -> int:
        """Store texts whose hash is not yet known. Returns the number of new descriptions."""
        shard = self.root / company / f"{date.isoformat()}.jsonl.gz"
        same_day: dict[str, str] = {}
        if shard.exists():
            same_day = {r["hash"]: r["text"] for r in read_jsonl_gz(shard)}
        known = self.known_hashes(company) - set(same_day)
        fresh = {h: t for h, t in texts.items() if h not in known}
        merged = {**same_day, **fresh}
        if not merged or merged.keys() == same_day.keys():
            return 0
        write_jsonl_gz(shard, ({"hash": h, "text": merged[h]} for h in sorted(merged)))
        index = sorted(known | set(merged))
        self._index_path(company).write_text("\n".join(index) + "\n", encoding="utf-8")
        return len(merged) - len(same_day)

    def load(self, company: str) -> dict[str, str]:
        """All stored descriptions of one company as ``{hash: text}``."""
        out: dict[str, str] = {}
        folder = self.root / company
        if folder.exists():
            for shard in sorted(folder.glob("*.jsonl.gz")):
                for row in read_jsonl_gz(shard):
                    out[row["hash"]] = row["text"]
        return out

    def companies(self) -> list[str]:
        if not self.root.exists():
            return []
        return sorted(p.name for p in self.root.iterdir() if p.is_dir())


class FeatureStore:
    """Durable per-description extraction results (derived facts, no description text).

    ``data/features/{company}/YYYY-MM-DD.jsonl.gz`` holds one row per description hash that
    was first extracted on that day. Because description *text* may be kept out of the public
    repository (see docs/legal_ethics.md), these rows let every later stage be rebuilt from
    the repository alone.
    """

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def load(self, company: str) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        folder = self.root / company
        if folder.exists():
            for shard in sorted(folder.glob("*.jsonl.gz")):
                for row in read_jsonl_gz(shard):
                    out[row["description_hash"]] = row
        return out

    def add(self, company: str, date: dt.date, rows: dict[str, dict[str, Any]]) -> int:
        """Store rows (keyed by description hash) not yet present with the same version."""
        known = self.load(company)
        shard = self.root / company / f"{date.isoformat()}.jsonl.gz"
        same_day = {r["description_hash"]: r for r in read_jsonl_gz(shard)} if shard.exists() else {}
        fresh = {
            h: r
            for h, r in rows.items()
            if h not in known or known[h].get("extractor_version") != r.get("extractor_version")
        }
        merged = {**same_day, **fresh}
        if not fresh or merged == same_day:
            return 0
        write_jsonl_gz(shard, (merged[h] for h in sorted(merged)))
        return len(fresh)
