"""Workday CXS adapter (``*.myworkdayjobs.com``).

Endpoints (public, the same ones the career site's own front-end calls)::

    POST https://{host}/wday/cxs/{tenant}/{site}/jobs
         {"appliedFacets": {...}, "limit": 20, "offset": 0, "searchText": ""}
    GET  https://{host}/wday/cxs/{tenant}/{site}{externalPath}

Known behaviours this adapter handles:

* ``limit`` is capped at 20 and ``offset`` at 2,000 results per query. Larger tenants are
  enumerated by recursively *slicing on facets* (job family, country, ...) until every
  slice has at most 2,000 results; results are de-duplicated on ``externalPath``.
* ``total`` is only reliable on the first page of a query (some tenants return 0 later).
* ``postedOn`` is a relative string ("Posted 3 Days Ago", "Posted 30+ Days Ago") and is
  absent on some tenants; the detail payload's ``startDate`` is exact.
* Datacenter IPs are frequently answered with HTTP 429 + an HTML block page. The polite
  client surfaces that as :class:`~talent_atlas.http.Blocked`; we never try to evade it.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Any, ClassVar

from talent_atlas.adapters.base import Adapter, normalize_employment_type, normalize_remote
from talent_atlas.geo import is_remote_text, parse_location, parse_locations
from talent_atlas.http import Blocked, BudgetExceeded
from talent_atlas.models import DatePrecision, ListResult, Posting

log = logging.getLogger(__name__)

PAGE_SIZE = 20
RESULT_CAP = 2000
MAX_SLICE_DEPTH = 3
# Facets that partition postings well, in order of preference. Anything else is a fallback.
_FACET_PREFERENCE = (
    "jobFamilyGroup", "locationCountry", "Location_Country", "workerSubType", "timeType",
    "locationHierarchy1", "locations",
)
_POSTED_RE = re.compile(r"posted\s+(\d+)(\+)?\s+days?\s+ago", re.I)
_ID_SUFFIX_RE = re.compile(r"_([A-Za-z0-9][A-Za-z0-9-]*)$")


def parse_posted_on(text: str | None, crawl_date: dt.date) -> tuple[dt.date | None, DatePrecision]:
    """Parse Workday's relative ``postedOn`` string into a date + precision."""
    if not text:
        return None, DatePrecision.UNKNOWN
    t = text.strip().lower()
    if "today" in t:
        return crawl_date, DatePrecision.RELATIVE
    if "yesterday" in t:
        return crawl_date - dt.timedelta(days=1), DatePrecision.RELATIVE
    m = _POSTED_RE.search(t)
    if m:
        days = int(m.group(1))
        precision = DatePrecision.AT_OR_BEFORE if m.group(2) else DatePrecision.RELATIVE
        return crawl_date - dt.timedelta(days=days), precision
    return None, DatePrecision.UNKNOWN


def source_id_from_path(external_path: str) -> str:
    """``/job/Boston-MA/Some-Title_REQ-30812`` → ``REQ-30812`` (title slugs can change)."""
    segment = external_path.rstrip("/").rsplit("/", 1)[-1]
    m = _ID_SUFFIX_RE.search(segment)
    return m.group(1) if m else segment


def flatten_facets(facets: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Flatten Workday's (possibly nested) facet tree into ``{facetParameter: leaf values}``."""
    out: dict[str, list[dict[str, Any]]] = {}

    def visit(facet: dict[str, Any]) -> None:
        values = facet.get("values") or []
        param = facet.get("facetParameter")
        if values and all("facetParameter" in v for v in values):
            for v in values:
                visit(v)
        elif param and values:
            out[param] = [v for v in values if "id" in v]

    for f in facets or []:
        visit(f)
    return out


def choose_slicing_facet(
    facets: dict[str, list[dict[str, Any]]], total: int, already: set[str]
) -> str | None:
    """Pick the facet to slice on: must (nearly) cover all postings; prefer small slices."""
    candidates: list[tuple[int, int, int, str]] = []
    for param, values in facets.items():
        if param in already or len(values) < 2:
            continue
        counts = [int(v.get("count") or 0) for v in values]
        if sum(counts) < 0.98 * total:  # facet does not cover every posting: would lose jobs
            continue
        over_cap = sum(1 for c in counts if c > RESULT_CAP)
        pref = _FACET_PREFERENCE.index(param) if param in _FACET_PREFERENCE else len(_FACET_PREFERENCE)
        candidates.append((over_cap, pref, max(counts), param))
    return min(candidates)[3] if candidates else None


class WorkdayAdapter(Adapter):
    name: ClassVar[str] = "workday"
    required_config: ClassVar[tuple[str, ...]] = ("host", "tenant", "site")
    default_min_interval_s: ClassVar[float] = 6.0  # Workday throttles after ~10 requests at 2.5 s

    # ------------------------------------------------------------------ URLs
    @property
    def _api_base(self) -> str:
        return f"https://{self.cfg['host']}/wday/cxs/{self.cfg['tenant']}/{self.cfg['site']}"

    @property
    def _public_base(self) -> str:
        locale = self.cfg.get("locale", "en-US")
        return f"https://{self.cfg['host']}/{locale}/{self.cfg['site']}"

    def _external_path(self, posting: Posting) -> str:
        return posting.apply_url.split(f"/{self.cfg['site']}", 1)[-1]

    # ------------------------------------------------------------------ list
    def _page(self, applied: dict[str, list[str]], offset: int) -> dict[str, Any]:
        payload = {"appliedFacets": applied, "limit": PAGE_SIZE, "offset": offset, "searchText": ""}
        data = self.client.post_for_json(f"{self._api_base}/jobs", payload)
        if not isinstance(data, dict) or "jobPostings" not in data:
            raise ValueError("unexpected Workday list payload (no 'jobPostings')")
        return data

    def list_postings(self) -> ListResult:
        found: dict[str, Posting] = {}
        notes: list[str] = []
        first = self._page({}, 0)
        reported_total = int(first.get("total") or 0)
        try:
            self._enumerate({}, first, found, notes, depth=0)
        except BudgetExceeded as exc:
            notes.append(f"request budget exhausted during enumeration: {exc}")
        except Blocked as exc:
            if not found:
                raise
            notes.append(f"gated during enumeration: {exc}")
        return ListResult(postings=list(found.values()), reported_total=reported_total, notes=notes)

    def _enumerate(
        self,
        applied: dict[str, list[str]],
        first: dict[str, Any],
        found: dict[str, Posting],
        notes: list[str],
        depth: int,
    ) -> None:
        total = int(first.get("total") or 0)
        if total > RESULT_CAP and depth < MAX_SLICE_DEPTH:
            facets = flatten_facets(first.get("facets") or [])
            facet = choose_slicing_facet(facets, total, set(applied))
            if facet:
                notes.append(f"sliced on facet '{facet}' at depth {depth} (total={total})")
                for value in facets[facet]:
                    if int(value.get("count") or 0) == 0:
                        continue
                    sub = {**applied, facet: [value["id"]]}
                    self._enumerate(sub, self._page(sub, 0), found, notes, depth + 1)
                return
            notes.append(f"no usable facet to slice total={total}; first {RESULT_CAP} only")
        elif total > RESULT_CAP:
            notes.append(f"slice still has total={total} at max depth; first {RESULT_CAP} only")

        page = first
        offset = 0
        while True:
            jobs = page.get("jobPostings") or []
            for job in jobs:
                posting = self._parse_stub(job)
                if posting is not None:
                    found.setdefault(posting.source_id, posting)
            offset += PAGE_SIZE
            if not jobs or offset >= min(total, RESULT_CAP):
                break
            page = self._page(applied, offset)

    def _parse_stub(self, job: dict[str, Any]) -> Posting | None:
        path = job.get("externalPath")
        title = job.get("title")
        if not path or not title:  # Workday emits title-less placeholders for unposted jobs
            return None
        bullets = [b for b in (job.get("bulletFields") or []) if isinstance(b, str)]
        loc_text = job.get("locationsText")
        posted, precision = parse_posted_on(job.get("postedOn"), self.crawl_date)
        return self.make_posting(
            raw=job,
            source_id=source_id_from_path(path),
            req_id=bullets[0] if bullets else source_id_from_path(path),
            title=title.strip(),
            locations=parse_locations([loc_text]),
            posted_date=posted,
            posted_date_precision=precision,
            remote="remote" if is_remote_text(loc_text) else None,
            apply_url=f"{self._public_base}{path}",
        )

    # ------------------------------------------------------------------ detail
    def fetch_detail(self, posting: Posting) -> Posting:
        data = self.client.get_json(f"{self._api_base}{self._external_path(posting)}")
        return self.parse_detail(posting, data)

    def parse_detail(self, posting: Posting, data: dict[str, Any]) -> Posting:
        info = data.get("jobPostingInfo") or {}
        locs = parse_locations([info.get("location"), *(info.get("additionalLocations") or [])])
        country = parse_location((info.get("country") or {}).get("descriptor"))
        if country and country.country and locs and not locs[0].country:
            # ``country`` describes the primary location only
            locs[0] = locs[0].model_copy(update={"country": country.country})
        updates: dict[str, Any] = {
            "title": (info.get("title") or "").strip() or None,
            "locations": locs,
            "employment_type": normalize_employment_type(info.get("timeType")),
            "remote": normalize_remote(info.get("remoteType")) or posting.remote,
            "req_id": info.get("jobReqId"),
        }
        start = info.get("startDate")
        if start:
            try:
                updates["posted_date"] = dt.date.fromisoformat(str(start)[:10])
                updates["posted_date_precision"] = DatePrecision.EXACT
            except ValueError:
                log.debug("unparseable Workday startDate %r", start)
        return self.with_description(posting, info.get("jobDescription") or "", data, **updates)
