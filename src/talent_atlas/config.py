"""Filesystem layout shared by all stages."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    """All paths are derived from two roots so that the offline demo can live elsewhere."""

    data_dir: Path = Path("data")
    site_dir: Path = Path("site/dist")
    registry: Path = Path("registry/companies.yaml")

    @property
    def snapshots(self) -> Path:
        return self.data_dir / "snapshots"

    @property
    def descriptions(self) -> Path:
        return self.data_dir / "descriptions"

    @property
    def derived(self) -> Path:
        return self.data_dir / "derived"

    @property
    def database(self) -> Path:
        return self.derived / "atlas.duckdb"
