"""Generic sitemap + schema.org JobPosting adapter (the vendor-neutral fallback route).

Registry config::

    ats: jsonld
    config:
      sitemaps: ["https://careers.example.com/sitemap.xml"]   # or "robots:https://host" to
                                           # use the sitemaps listed in that host's robots.txt
      url_pattern: "/job/"                 # regex a URL must match to count as a job page
      id_pattern: "/job/[^/]+/(\\d+)"       # optional regex; group 1 = stable posting id
      url_suffix: ""                       # optional string appended when fetching a page
      max_urls: 20000                      # optional safety cap

Enumeration = the sitemap (``reported_total`` is the number of matching URLs, so
"completeness" here means "we read the whole sitemap", which is weaker than an ATS total).
Each posting costs one page fetch, which the crawl orchestrator spreads over several days
under the request budget; ``lastmod`` is used as a provisional posted-date lower bound.
"""

from __future__ import annotations

import re
from typing import Any, ClassVar
from urllib.parse import unquote, urlsplit

from talent_atlas.adapters.base import Adapter
from talent_atlas.adapters.sitemap import SitemapEntry, fetch_sitemap_entries
from talent_atlas.adapters.structured import extract_job_fields
from talent_atlas.models import DatePrecision, ListResult, Posting


def title_from_slug(url: str) -> str:
    """Provisional title from a URL slug; replaced by the real title on detail fetch."""
    segments = [s for s in urlsplit(url).path.split("/") if s]
    wordy = [s for s in segments if re.search(r"[A-Za-z]{3,}", s) and s.lower() not in
             {"job", "jobs", "en", "us", "careers", "en-us", "global"}]
    slug = unquote(wordy[-1]) if wordy else (segments[-1] if segments else url)
    return re.sub(r"[-_+]+", " ", slug).strip() or url


class JsonLdAdapter(Adapter):
    name: ClassVar[str] = "jsonld"
    required_config: ClassVar[tuple[str, ...]] = ("sitemaps",)
    default_url_pattern: ClassVar[str] = r"/jobs?/"
    default_id_pattern: ClassVar[str | None] = None
    # Whether <lastmod> reflects per-page edits (True) or a site-wide regeneration date.
    lastmod_is_meaningful: ClassVar[bool] = True

    def _job_entries(self) -> tuple[list[SitemapEntry], list[str]]:
        pattern = re.compile(self.cfg.get("url_pattern") or self.default_url_pattern)
        all_entries, failures = fetch_sitemap_entries(self.client, list(self.cfg["sitemaps"]))
        entries = [e for e in all_entries if pattern.search(e.url)]
        return entries[: int(self.cfg.get("max_urls", 30000))], failures

    def source_id_for(self, url: str) -> str:
        pattern = self.cfg.get("id_pattern") or self.default_id_pattern
        if pattern:
            m = re.search(pattern, url)
            if m:
                return m.group(1)
        parts = urlsplit(url)
        return unquote(parts.path.strip("/")) or url

    def list_postings(self) -> ListResult:
        entries, failures = self._job_entries()
        found: dict[str, Posting] = {}
        use_lastmod = bool(self.cfg.get("use_lastmod", self.lastmod_is_meaningful))
        for entry in entries:
            e = entry if use_lastmod else SitemapEntry(entry.url, None)
            sid = self.source_id_for(e.url)
            if sid in found:
                continue
            found[sid] = self.make_posting(
                raw={"url": e.url},
                source_id=sid,
                title=title_from_slug(e.url),
                apply_url=e.url,
                list_token=e.lastmod.isoformat() if e.lastmod else None,
                posted_date=e.lastmod,
                posted_date_precision=DatePrecision.AT_OR_BEFORE if e.lastmod else DatePrecision.UNKNOWN,
            )
        notes = ["enumerated from sitemap: total is the sitemap URL count, not an ATS total"]
        if failures:
            # the orchestrator downgrades the crawl to "partial" on this note
            notes.append("incomplete sitemap: could not read " + "; ".join(failures[:5]))
        return ListResult(postings=list(found.values()), reported_total=len(found), notes=notes)

    def fetch_detail(self, posting: Posting) -> Posting:
        resp = self.client.get(posting.apply_url + str(self.cfg.get("url_suffix", "")))
        return self.parse_detail(posting, resp.text)

    def extract_fields(self, html: str) -> dict[str, Any] | None:
        return extract_job_fields(html)

    def parse_detail(self, posting: Posting, html: str) -> Posting:
        fields = self.extract_fields(html)
        if not fields or not fields.get("title"):
            raise ValueError(f"no schema.org JobPosting found at {posting.apply_url}")
        updates: dict[str, Any] = {
            "title": fields["title"],
            "locations": fields.get("locations") or [],
            "employment_type": fields.get("employment_type"),
            "remote": fields.get("remote"),
            "req_id": fields.get("req_id"),
            "department": fields.get("department"),
        }
        if fields.get("posted_date"):
            updates["posted_date"] = fields["posted_date"]
            updates["posted_date_precision"] = DatePrecision.EXACT
        return self.with_description(
            posting, fields.get("description_html") or "", {"url": posting.apply_url, "f": str(fields)},
            **updates,
        )
