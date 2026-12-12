"""SmartRecruiters public Posting API adapter.

    GET https://api.smartrecruiters.com/v1/companies/{company_id}/postings?limit=100&offset=N
    GET https://api.smartrecruiters.com/v1/companies/{company_id}/postings/{posting_id}

The list reports ``totalFound``. The payload's ``creator`` (a recruiter's name) is never
read: this project stores no personal data.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, ClassVar

from talent_atlas.adapters.base import Adapter, normalize_employment_type
from talent_atlas.geo import location_from_parts
from talent_atlas.http import Blocked, BudgetExceeded
from talent_atlas.models import DatePrecision, ListResult, Posting

PAGE_SIZE = 100
_SECTION_ORDER = ("jobDescription", "qualifications", "additionalInformation")


class SmartRecruitersAdapter(Adapter):
    name: ClassVar[str] = "smartrecruiters"
    required_config: ClassVar[tuple[str, ...]] = ("company_id",)

    @property
    def _base(self) -> str:
        return f"https://api.smartrecruiters.com/v1/companies/{self.cfg['company_id']}/postings"

    def list_postings(self) -> ListResult:
        found: dict[str, Posting] = {}
        notes: list[str] = []
        total: int | None = None
        offset = 0
        try:
            while True:
                data = self.client.get_json(f"{self._base}?limit={PAGE_SIZE}&offset={offset}")
                if total is None:
                    total = int(data.get("totalFound") or 0)
                content = data.get("content") or []
                for job in content:
                    posting = self._parse_stub(job)
                    if posting is not None:
                        found.setdefault(posting.source_id, posting)
                offset += PAGE_SIZE
                if not content or offset >= (total or 0):
                    break
        except BudgetExceeded as exc:
            notes.append(f"request budget exhausted during enumeration: {exc}")
        except Blocked as exc:
            if not found:
                raise
            notes.append(f"gated during enumeration: {exc}")
        return ListResult(postings=list(found.values()), reported_total=total, notes=notes)

    def _parse_stub(self, job: dict[str, Any]) -> Posting | None:
        if not job.get("id") or not job.get("name"):
            return None
        loc = job.get("location") or {}
        location = location_from_parts(
            loc.get("city"), loc.get("region"), loc.get("country"), raw=loc.get("fullLocation")
        )
        remote = "remote" if loc.get("remote") else "hybrid" if loc.get("hybrid") else None
        posted = None
        if job.get("releasedDate"):
            try:
                posted = dt.date.fromisoformat(str(job["releasedDate"])[:10])
            except ValueError:
                posted = None
        department = (job.get("department") or {}).get("label") or (job.get("function") or {}).get(
            "label"
        )
        public_host = self.cfg.get("public_host", "jobs.smartrecruiters.com")
        return self.make_posting(
            raw={k: v for k, v in job.items() if k != "creator"},
            source_id=str(job["id"]),
            req_id=job.get("refNumber") or None,
            title=str(job["name"]).strip(),
            locations=[location] if location else [],
            posted_date=posted,
            posted_date_precision=DatePrecision.EXACT if posted else DatePrecision.UNKNOWN,
            employment_type=normalize_employment_type(
                (job.get("typeOfEmployment") or {}).get("label")
            ),
            remote=remote,
            department=department,
            apply_url=f"https://{public_host}/{self.cfg['company_id']}/{job['id']}",
        )

    def fetch_detail(self, posting: Posting) -> Posting:
        data = self.client.get_json(f"{self._base}/{posting.source_id}")
        return self.parse_detail(posting, data)

    def parse_detail(self, posting: Posting, data: dict[str, Any]) -> Posting:
        sections = (data.get("jobAd") or {}).get("sections") or {}
        parts: list[str] = []
        # companyDescription is pure boilerplate and identical across postings: skipped.
        for key in _SECTION_ORDER:
            sec = sections.get(key) or {}
            if sec.get("text"):
                parts.append(f"<h3>{sec.get('title') or key}</h3>{sec['text']}")
        raw = {k: v for k, v in data.items() if k != "creator"}
        return self.with_description(
            posting, "\n".join(parts), raw, apply_url=data.get("postingUrl") or None
        )
