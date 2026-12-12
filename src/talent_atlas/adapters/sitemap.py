"""Sitemap reading (urlset + sitemapindex, optional gzip), tolerant of odd namespaces."""

from __future__ import annotations

import datetime as dt
import gzip
import html
import re
from dataclasses import dataclass

from talent_atlas.adapters.structured import parse_date
from talent_atlas.http import Blocked, HttpError, PoliteClient

_URL_BLOCK_RE = re.compile(r"<url\b[^>]*>(.*?)</url>", re.S | re.I)
_SITEMAP_BLOCK_RE = re.compile(r"<sitemap\b[^>]*>(.*?)</sitemap>", re.S | re.I)
_LOC_RE = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</loc>", re.S | re.I)
_LASTMOD_RE = re.compile(r"<lastmod>\s*(.*?)\s*</lastmod>", re.S | re.I)
MAX_SITEMAPS = 60  # safety valve for sitemap indexes


@dataclass(frozen=True)
class SitemapEntry:
    url: str
    lastmod: dt.date | None = None


def parse_sitemap(xml: str) -> tuple[list[SitemapEntry], list[str]]:
    """Return ``(url entries, child sitemap URLs)``. Regex-based on purpose: real-world
    sitemaps use non-standard namespaces and are occasionally malformed."""
    children = []
    for block in _SITEMAP_BLOCK_RE.findall(xml):
        m = _LOC_RE.search(block)
        if m:
            children.append(html.unescape(m.group(1).strip()))
    entries = []
    for block in _URL_BLOCK_RE.findall(xml):
        m = _LOC_RE.search(block)
        if not m:
            continue
        lm = _LASTMOD_RE.search(block)
        entries.append(
            SitemapEntry(html.unescape(m.group(1).strip()), parse_date(lm.group(1)) if lm else None)
        )
    return entries, children


def fetch_sitemap_entries(
    client: PoliteClient, roots: list[str]
) -> tuple[list[SitemapEntry], list[str]]:
    """Fetch sitemap(s), following sitemap indexes breadth-first; de-duplicates URLs.

    A root of the form ``robots:https://host`` expands to the sitemaps that host's
    robots.txt advertises. Returns ``(entries, failures)``; a sitemap that cannot be read is
    reported in ``failures`` instead of aborting (unless nothing at all could be read and the
    host is gating us, in which case :class:`Blocked` propagates).
    """
    queue: list[str] = []
    for root in roots:
        if root.startswith("robots:"):
            host = root[len("robots:") :].rstrip("/")
            listed = client.robots_sitemaps(host + "/")
            queue.extend(listed or [host + "/sitemap.xml"])
        else:
            queue.append(root)
    seen_maps: set[str] = set()
    out: dict[str, SitemapEntry] = {}
    failures: list[str] = []
    blocked: Blocked | None = None
    while queue and len(seen_maps) < MAX_SITEMAPS:
        url = queue.pop(0)
        if url in seen_maps:
            continue
        seen_maps.add(url)
        try:
            resp = client.get(url)
        except Blocked as exc:
            blocked = exc
            failures.append(f"{url} ({exc.status})")
            continue
        except HttpError as exc:
            failures.append(f"{url} ({exc.status or type(exc).__name__})")
            continue
        body = resp.content
        if body[:2] == b"\x1f\x8b":
            body = gzip.decompress(body)
        text = body.decode("utf-8", errors="replace")
        if not re.search(r"<(?:urlset|sitemapindex)\b", text, re.I):
            # an HTML error / maintenance page served with HTTP 200 is not "an empty sitemap"
            failures.append(f"{url} (not a sitemap document)")
            continue
        entries, children = parse_sitemap(text)
        queue.extend(children)
        for e in entries:
            out.setdefault(e.url, e)
    if not out and blocked is not None:
        raise blocked
    return list(out.values()), failures
