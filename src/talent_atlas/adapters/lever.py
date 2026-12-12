"""Lever postings API adapter.

``GET https://api.lever.co/v0/postings/{site}?mode=json`` (``api.eu.lever.co`` for EU
tenants) returns all published postings with full text. No total is reported; the response
is a single unpaginated array, so a 200 response is treated as complete.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, ClassVar

from talent_atlas.adapters.base import Adapter, normalize_employment_type, normalize_remote
from talent_atlas.geo import parse_locations
from talent_atlas.models import DatePrecision, ListResult, Posting


class LeverAdapter(Adapter):
    name: ClassVar[str] = "lever"
    list_has_description: ClassVar[bool] = True
    required_config: ClassVar[tuple[str, ...]] = ("site",)

    def list_postings(self) -> ListResult:
        host = self.cfg.get("api_host", "api.lever.co")
        data = self.client.get_json(f"https://{host}/v0/postings/{self.cfg['site']}?mode=json")
        if not isinstance(data, list):
            raise ValueError("unexpected Lever payload (expected a JSON array)")
        postings = [p for p in (self._parse(j) for j in data) if p is not None]
        return ListResult(postings=postings, reported_total=len(data))

    def _parse(self, job: dict[str, Any]) -> Posting | None:
        if not job.get("id") or not job.get("text"):
            return None
        cats = job.get("categories") or {}
        raw_locs = cats.get("allLocations") or [cats.get("location")]
        parts = [job.get("description") or ""]
        for lst in job.get("lists") or []:
            parts.append(f"<h3>{lst.get('text', '')}</h3><ul>{lst.get('content', '')}</ul>")
        parts.append(job.get("additional") or "")
        if job.get("salaryDescription"):
            parts.append(str(job["salaryDescription"]))
        rng = job.get("salaryRange") or {}
        if rng.get("min") and rng.get("max"):
            parts.append(
                f"<p>Salary range: {rng.get('currency', '')} {rng['min']} - {rng['max']} "
                f"per {rng.get('interval', 'year')}</p>"
            )
        posted = None
        if job.get("createdAt"):
            posted = dt.datetime.fromtimestamp(int(job["createdAt"]) / 1000, tz=dt.UTC).date()
        return self.make_posting(
            raw=job,
            description_html="\n".join(parts),
            source_id=str(job["id"]),
            title=str(job["text"]).strip(),
            locations=parse_locations(list(raw_locs)),
            posted_date=posted,
            posted_date_precision=DatePrecision.EXACT if posted else DatePrecision.UNKNOWN,
            employment_type=normalize_employment_type(cats.get("commitment")),
            remote=normalize_remote(job.get("workplaceType")),
            department=cats.get("department") or cats.get("team"),
            apply_url=job.get("hostedUrl")
            or f"https://jobs.lever.co/{self.cfg['site']}/{job['id']}",
        )
