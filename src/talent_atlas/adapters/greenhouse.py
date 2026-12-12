"""Greenhouse job-board API adapter.

``GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true`` returns
every open job including its (entity-escaped) HTML description in one response, so no
detail requests are needed and ``meta.total`` gives a completeness check.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, ClassVar

from talent_atlas.adapters.base import Adapter
from talent_atlas.geo import is_remote_text, parse_locations
from talent_atlas.models import DatePrecision, ListResult, Posting


def _iso_date(value: Any) -> dt.date | None:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


class GreenhouseAdapter(Adapter):
    name: ClassVar[str] = "greenhouse"
    list_has_description: ClassVar[bool] = True
    required_config: ClassVar[tuple[str, ...]] = ("board_token",)

    def list_postings(self) -> ListResult:
        host = self.cfg.get("api_host", "boards-api.greenhouse.io")
        url = f"https://{host}/v1/boards/{self.cfg['board_token']}/jobs?content=true"
        data = self.client.get_json(url)
        jobs = data.get("jobs") or []
        postings = [p for p in (self._parse(j) for j in jobs) if p is not None]
        total = (data.get("meta") or {}).get("total")
        return ListResult(postings=postings, reported_total=total if total is not None else len(jobs))

    def _parse(self, job: dict[str, Any]) -> Posting | None:
        if not job.get("id") or not job.get("title"):
            return None
        loc_name = (job.get("location") or {}).get("name")
        # "A; B; C" multi-location strings are common on Greenhouse boards
        raw_locs = [s.strip() for s in (loc_name or "").split(";")] if loc_name else []
        if not raw_locs:
            raw_locs = [o.get("location") or o.get("name") for o in job.get("offices") or []]
        departments = [d.get("name") for d in job.get("departments") or [] if d.get("name")]
        posted = _iso_date(job.get("first_published"))
        return self.make_posting(
            raw=job,
            description_html=job.get("content") or "",
            source_id=str(job["id"]),
            req_id=job.get("requisition_id") or None,
            title=str(job["title"]).strip(),
            locations=parse_locations(raw_locs),
            posted_date=posted,
            posted_date_precision=DatePrecision.EXACT if posted else DatePrecision.UNKNOWN,
            remote="remote" if is_remote_text(loc_name) else None,
            department=departments[0] if departments else None,
            apply_url=job.get("absolute_url")
            or f"https://boards.greenhouse.io/{self.cfg['board_token']}/jobs/{job['id']}",
        )
