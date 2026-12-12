"""Phenom career-site adapter (also fits TalentBrew-style sites).

Phenom sites advertise ``/{country}/{lang}/sitemap_index.xml`` in robots.txt and embed a
schema.org JobPosting JSON-LD block in every ``/job/{id}/{slug}`` page, so this is the
generic sitemap + JSON-LD route with Phenom-specific defaults.
"""

from __future__ import annotations

from typing import ClassVar

from talent_atlas.adapters.jsonld import JsonLdAdapter


class PhenomAdapter(JsonLdAdapter):
    name: ClassVar[str] = "phenom"
    default_url_pattern: ClassVar[str] = r"/job/[^/]+/[^/]+"
    default_id_pattern: ClassVar[str | None] = r"/job/([^/]+)/"
