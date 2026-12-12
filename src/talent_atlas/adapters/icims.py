"""iCIMS career-portal adapter (UNTESTED against live data; no top-50 company needed it yet).

iCIMS portals (``careers-{company}.icims.com``) list job pages in ``/sitemap.xml`` and embed
JSON-LD JobPosting in the iframe view of each job page (``?in_iframe=1``), so this is the
generic route with iCIMS defaults.
"""

from __future__ import annotations

from typing import ClassVar

from talent_atlas.adapters.jsonld import JsonLdAdapter
from talent_atlas.models import Posting


class IcimsAdapter(JsonLdAdapter):
    name: ClassVar[str] = "icims"
    default_url_pattern: ClassVar[str] = r"/jobs/\d+/[^/]+/job"
    default_id_pattern: ClassVar[str | None] = r"/jobs/(\d+)/"

    def fetch_detail(self, posting: Posting) -> Posting:
        self.cfg.setdefault("url_suffix", "?in_iframe=1")
        return super().fetch_detail(posting)
