"""Adapter interface: one class per ATS vendor, all returning canonical ``Posting`` objects."""

from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from typing import Any, ClassVar

from talent_atlas.http import PoliteClient
from talent_atlas.models import ListResult, Posting
from talent_atlas.registry import Company, Route
from talent_atlas.textutil import clean_description, sha256_hex, stable_json

_EMPTY_VALUES = frozenset({"", "not applicable", "n/a", "na", "none", "unavailable", "null"})


class AdapterConfigError(ValueError):
    """The registry entry lacks a parameter this adapter needs."""


class Adapter(ABC):
    """Base class for ATS adapters.

    Lifecycle of one crawl::

        result = adapter.list_postings()          # cheap enumeration (+ reported total)
        full   = adapter.fetch_detail(posting)    # one request per posting, when needed

    Adapters whose list endpoint already returns the full description set
    ``list_has_description = True`` and need not override :meth:`fetch_detail`.
    """

    name: ClassVar[str]
    list_has_description: ClassVar[bool] = False
    required_config: ClassVar[tuple[str, ...]] = ()

    default_min_interval_s: ClassVar[float] = 2.0  # project rule: <= 1 request / 2 s / host

    def __init__(
        self, company: Company, route: Route, client: PoliteClient, crawl_date: dt.date
    ) -> None:
        missing = [k for k in self.required_config if not route.config.get(k)]
        if missing:
            raise AdapterConfigError(
                f"{company.slug}: adapter '{self.name}' requires config keys {missing}"
            )
        self.company = company
        self.client = client
        self.crawl_date = crawl_date
        self.route = route
        self.cfg: dict[str, Any] = route.config

    @abstractmethod
    def list_postings(self) -> ListResult:
        """Enumerate all currently open postings."""

    def fetch_detail(self, posting: Posting) -> Posting:
        """Return ``posting`` enriched with description and detail-only fields."""
        return posting

    # ------------------------------------------------------------------ helpers
    def make_posting(self, *, raw: Any, description_html: str | None = None, **fields: Any) -> Posting:
        """Build a Posting, cleaning + hashing the description and hashing the raw payload."""
        description: str | None = None
        description_hash: str | None = None
        detail_date: dt.date | None = None
        if description_html is not None:
            description = clean_description(description_html)
            description_hash = sha256_hex(description)[:32]
            detail_date = self.crawl_date
        dept = fields.get("department")
        if isinstance(dept, str) and dept.strip().lower() in _EMPTY_VALUES:
            fields["department"] = None
        return Posting(
            company=self.company.slug,
            ats=self.name,
            description=description,
            description_hash=description_hash,
            detail_date=detail_date,
            raw_hash=sha256_hex(stable_json(raw))[:32],
            **fields,
        )

    def with_description(self, posting: Posting, description_html: str | None, raw: Any,
                         **updates: Any) -> Posting:
        """Copy ``posting`` with a freshly fetched description and optional field updates."""
        description = clean_description(description_html)
        clean_updates = {k: v for k, v in updates.items() if v is not None and v != []}
        return posting.model_copy(
            update={
                "description": description,
                "description_hash": sha256_hex(description)[:32],
                "detail_date": self.crawl_date,
                "raw_hash": sha256_hex(stable_json(raw))[:32],
                **clean_updates,
            }
        )


def normalize_employment_type(value: str | None) -> str | None:
    """Map vendor vocabulary onto: full_time / part_time / contract / intern / temporary."""
    if not value:
        return None
    v = value.strip().lower().replace("-", " ").replace("_", " ")
    if "intern" in v or "co op" in v or "trainee" in v or "apprentice" in v:
        return "intern"
    if "part" in v:
        return "part_time"
    if "contract" in v or "fixed term" in v or "contingent" in v:
        return "contract"
    if "temp" in v or "seasonal" in v:
        return "temporary"
    if "full" in v or "permanent" in v or "regular" in v:
        return "full_time"
    return None


def normalize_remote(value: str | None) -> str | None:
    """Map vendor vocabulary onto: remote / hybrid / onsite."""
    if not value:
        return None
    v = value.strip().lower().replace("-", " ").replace("_", " ")
    if "hybrid" in v or "flex" in v:
        return "hybrid"
    if "remote" in v or "telecommute" in v or "virtual" in v or "home" in v:
        return "remote"
    if "site" in v or "office" in v:
        return "onsite"
    return None
