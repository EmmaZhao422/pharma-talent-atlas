"""Eightfold career-site API adapter. Two generations of the public API exist:

``api: apply_v2`` (default; e.g. Teva)::

    GET https://{host}/api/apply/v2/jobs?domain={domain}&start=N&num=10&sort_by=timestamp
    GET https://{host}/api/apply/v2/jobs/{id}?domain={domain}

``api: pcsx`` (e.g. BMS, where apply/v2 answers 403)::

    GET https://{host}/api/pcsx/search?domain={domain}&query=&location=&start=N
    GET https://{host}/api/pcsx/position_details?position_id={id}&domain={domain}&hl=en

Both report a total ``count`` and return 10 positions per page without the description;
the detail endpoint returns the full HTML. Timestamps are epoch seconds. Eightfold
robots.txt files say ``Disallow: /`` followed by explicit ``Allow: /api/apply`` and
``Allow: /api/pcsx`` lines, so these routes are permitted (longest-match rule).
"""

from __future__ import annotations

import datetime as dt
from typing import Any, ClassVar

from talent_atlas.adapters.base import _EMPTY_VALUES, Adapter, normalize_remote
from talent_atlas.geo import parse_locations
from talent_atlas.http import Blocked, BudgetExceeded
from talent_atlas.models import DatePrecision, ListResult, Posting

PAGE_SIZE = 10


class EightfoldAdapter(Adapter):
    name: ClassVar[str] = "eightfold"
    required_config: ClassVar[tuple[str, ...]] = ("host", "domain")

    @property
    def _pcsx(self) -> bool:
        return str(self.cfg.get("api", "apply_v2")) == "pcsx"

    @property
    def _base(self) -> str:
        return f"https://{self.cfg['host']}/api/apply/v2/jobs"

    def _list_page(self, start: int) -> tuple[list[dict[str, Any]], int]:
        if self._pcsx:
            url = (f"https://{self.cfg['host']}/api/pcsx/search?domain={self.cfg['domain']}"
                   f"&query=&location=&start={start}")
            data = self.client.get_json(url).get("data") or {}
        else:
            url = (f"{self._base}?domain={self.cfg['domain']}&start={start}&num={PAGE_SIZE}"
                   "&sort_by=timestamp")
            data = self.client.get_json(url)
        return list(data.get("positions") or []), int(data.get("count") or 0)

    def list_postings(self) -> ListResult:
        found: dict[str, Posting] = {}
        notes: list[str] = []
        total: int | None = None
        start = 0
        try:
            while True:
                positions, count = self._list_page(start)
                if total is None:
                    total = count
                for pos in positions:
                    posting = self._parse_stub(pos)
                    if posting is not None:
                        found.setdefault(posting.source_id, posting)
                start += PAGE_SIZE
                if not positions or start >= (total or 0):
                    break
        except BudgetExceeded as exc:
            notes.append(f"request budget exhausted during enumeration: {exc}")
        except Blocked as exc:
            if not found:
                raise
            notes.append(f"gated during enumeration: {exc}")
        return ListResult(postings=list(found.values()), reported_total=total, notes=notes)

    def _fields(self, pos: dict[str, Any]) -> dict[str, Any]:
        raw_locs = (
            pos.get("standardizedLocations") or pos.get("locations") or [pos.get("location")]
        )
        posted = None
        ts = pos.get("t_create") or pos.get("postedTs") or pos.get("creationTs")
        if ts:
            posted = dt.datetime.fromtimestamp(int(ts), tz=dt.UTC).date()
        req = pos.get("display_job_id") or pos.get("displayJobId") or pos.get("ats_job_id")
        return {
            "req_id": str(req or pos.get("atsJobId") or "") or None,
            # ``posting_name`` is the public title; ``name`` can be an internal job-code title
            "title": str(pos.get("posting_name") or pos.get("name") or "").strip(),
            "locations": parse_locations(list(raw_locs)),
            "posted_date": posted,
            "posted_date_precision": DatePrecision.EXACT if posted else DatePrecision.UNKNOWN,
            "remote": normalize_remote(
                pos.get("work_location_option") or pos.get("workLocationOption")
            ),
            "department": next(
                (d for d in (pos.get("department"), pos.get("business_unit"))
                 if d and str(d).strip().lower() not in _EMPTY_VALUES),
                None,
            ),
        }

    def _parse_stub(self, pos: dict[str, Any]) -> Posting | None:
        fields = self._fields(pos)
        if not pos.get("id") or not fields["title"]:
            return None
        return self.make_posting(
            raw=pos,
            source_id=str(pos["id"]),
            list_token=str(pos.get("t_update") or pos.get("postedTs") or "") or None,
            apply_url=pos.get("canonicalPositionUrl")
            or f"https://{self.cfg['host']}/careers/job/{pos['id']}",
            **fields,
        )

    def fetch_detail(self, posting: Posting) -> Posting:
        if self._pcsx:
            url = (f"https://{self.cfg['host']}/api/pcsx/position_details"
                   f"?position_id={posting.source_id}&domain={self.cfg['domain']}&hl=en")
            data = self.client.get_json(url).get("data") or {}
        else:
            data = self.client.get_json(
                f"{self._base}/{posting.source_id}?domain={self.cfg['domain']}"
            )
        return self.parse_detail(posting, data)

    def parse_detail(self, posting: Posting, data: dict[str, Any]) -> Posting:
        fields = self._fields(data)
        # the detail payload reports work_location_option=None; keep the list value then
        updates = {k: v for k, v in fields.items() if k in {"title", "locations", "department"}}
        drop = {"urls", "branding", "positionExtraDetails", "positionUserActions"}
        raw = {k: v for k, v in data.items() if k not in drop}
        html = data.get("job_description") or data.get("jobDescription") or ""
        return self.with_description(posting, html, raw, **updates)
