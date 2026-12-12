"""Git-scraping storage layout.

::

    data/snapshots/YYYY-MM-DD/{company}.jsonl.gz    light posting rows (ids, hashes, fields)
    data/snapshots/YYYY-MM-DD/{company}.meta.json   crawl-health record (always written)
    data/descriptions/{company}/YYYY-MM-DD.jsonl.gz description text first seen that day
    data/descriptions/{company}/index.txt           one description hash per line (append-only)

Design rules:

* files are **write-once per day** and byte-deterministic (sorted rows, gzip mtime = 0), so
  re-running a stage is idempotent and git never stores a blob twice;
* description text (the bulk of the bytes) is stored once per content hash;
* a snapshot is only ever replaced by an equal-or-better crawl of the same day.
"""

from __future__ import annotations

import datetime as dt
import gzip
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

    def __init__(self, data_dir: Path | str) -> None:
        self.data_dir = Path(data_dir)
        self.root = self.data_dir / "snapshots"
        self.descriptions = DescriptionStore(self.data_dir / "descriptions")

    # ------------------------------------------------------------------ paths
    def snapshot_path(self, date: dt.date, company: str) -> Path:
        return self.root / date.isoformat() / f"{company}.jsonl.gz"

    def meta_path(self, date: dt.date, company: str) -> Path:
        return self.root / date.isoformat() / f"{company}.meta.json"

    # ------------------------------------------------------------------ write
    def write(self, health: CrawlHealth, postings: list[Posting] | None) -> bool:
        """Persist one company-day. Returns False if an existing better crawl was kept."""
        existing = self.read_health(health.crawl_date, health.company)
        if existing is not None and _STATUS_RANK[existing.status] > _STATUS_RANK[health.status]:
            return False
        snap = self.snapshot_path(health.crawl_date, health.company)
        if postings is not None and health.status in (CrawlStatus.COMPLETE, CrawlStatus.PARTIAL):
            rows = sorted((p.to_snapshot_row() for p in postings), key=lambda r: r["posting_key"])
            write_jsonl_gz(snap, rows)
            new_desc = {
                p.description_hash: p.description
                for p in postings
                if p.description_hash and p.description is not None
            }
            self.descriptions.add(health.company, health.crawl_date, new_desc)
        elif snap.exists():
            snap.unlink()
        meta = self.meta_path(health.crawl_date, health.company)
        meta.parent.mkdir(parents=True, exist_ok=True)
        meta.write_text(
            json.dumps(health.model_dump(mode="json"), indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return True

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
        path = self.snapshot_path(date, company)
        return read_jsonl_gz(path) if path.exists() else []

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
            if d >= date:
                continue
            path = self.snapshot_path(d, company)
            if not path.exists():
                continue
            rows = read_jsonl_gz(path)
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
