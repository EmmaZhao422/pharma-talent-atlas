"""A small RFC 9309 robots.txt matcher.

The standard library's ``urllib.robotparser`` applies rules in file order and has no
wildcard support, which gives wrong answers on real career sites, e.g.::

    Disallow: /            # careers.teva: everything is off limits ...
    Allow: /api/apply      # ... except the public job API   (longest match must win)

    Disallow: */apply      # Phenom sites: wildcard rules

Semantics implemented (RFC 9309 unless noted):

* **Group selection.** The groups whose ``User-agent`` product token equals ours
  (case-insensitive) apply; if there is none, the ``*`` groups apply. *All* groups naming
  the same agent are merged (section 2.2.1): real files often contain two ``User-agent: *``
  blocks, and reading only the first one would ignore half the rules.
* **Stricter than the RFC on purpose:** a group whose agent token is merely *contained in*
  ours (``User-agent: bot`` vs. ``PharmaTalentAtlasBot``) can only ever add restrictions:
  a URL must be allowed by the RFC group **and** by every such group. A sloppy "bots keep
  out" rule is honoured; a sloppy match can never grant access.
* **Group boundaries.** A run of ``User-agent`` lines shares the rules that follow. Only a
  rule line (``Allow`` / ``Disallow`` / ``Crawl-delay`` / ``Request-rate``) ends the run;
  ``Sitemap`` and unknown lines do not (as in Google's parser), which again errs on the side
  of applying more rules to us.
* **Matching.** Longest pattern wins, ``Allow`` wins ties; ``*`` matches any sequence, a
  trailing ``$`` anchors the end; the query string is part of the path. Percent-encoding is
  normalised before comparing: unreserved characters are decoded, other escapes are kept
  (``%2F`` is not ``/``) with upper-case hex, non-ASCII characters are UTF-8 escaped.
* ``Crawl-delay`` (seconds) and ``Request-rate: n/m`` (n requests per m seconds) are not in
  the RFC but are honoured: :meth:`RobotsRules.crawl_delay` returns the largest delay asked.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import quote, urlsplit

_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_PCT_RE = re.compile(r"%([0-9A-Fa-f]{2})")
_TOKEN_RE = re.compile(r"[A-Za-z_-]+")
_RULE_KEYS = {"allow", "disallow", "crawl-delay", "request-rate"}
_KEY_ALIASES = {"useragent": "user-agent", "user agent": "user-agent", "crawldelay": "crawl-delay"}


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)  # lower-cased product tokens, or "*"
    rules: list[tuple[bool, str]] = field(default_factory=list)  # (allow, normalised pattern)
    crawl_delay: float | None = None


def normalize_path(value: str) -> str:
    """Canonical form used on both sides of a comparison (RFC 9309 section 2.2.2)."""
    value = quote(value, safe="/%?&=+*$:@!,;~'()[]#-._")  # escapes non-ASCII and spaces only

    def fix(m: re.Match[str]) -> str:
        ch = chr(int(m.group(1), 16))
        return ch if ch in _UNRESERVED else "%" + m.group(1).upper()

    return _PCT_RE.sub(fix, value)


@lru_cache(maxsize=4096)
def _pattern_to_regex(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    body = ".*".join(re.escape(part) for part in pattern.split("*"))
    return re.compile(body + ("$" if anchored else ""), re.S)


def product_token(user_agent: str) -> str:
    """``PharmaTalentAtlasBot/0.1 (+https://...)`` -> ``pharmatalentatlasbot``."""
    m = _TOKEN_RE.match(user_agent.strip())
    return m.group(0).lower() if m else ""


class RobotsRules:
    """Parsed robots.txt with ``allowed(user_agent, url)`` and ``crawl_delay(user_agent)``."""

    def __init__(self, text: str) -> None:
        self.groups: list[_Group] = []
        self.sitemaps: list[str] = []
        self._parse(text)

    # ------------------------------------------------------------------ parsing
    def _parse(self, text: str) -> None:
        current: _Group | None = None
        in_agent_run = False
        for raw_line in text.lstrip("﻿").splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            key = _KEY_ALIASES.get(key.lower(), key.lower())
            if key == "user-agent":
                if current is None or not in_agent_run:
                    current = _Group()
                    self.groups.append(current)
                token = "*" if value.strip().startswith("*") else product_token(value)
                if token:
                    current.agents.append(token)
                in_agent_run = True
                continue
            if key == "sitemap":
                self.sitemaps.append(value)
                continue
            if key not in _RULE_KEYS:
                continue  # unknown record: belongs to no group and does not end an agent run
            in_agent_run = False
            if current is None:
                continue  # rule before any User-agent line: ignored (RFC 9309)
            if key in ("allow", "disallow"):
                if value:  # an empty Disallow means "allow everything"
                    current.rules.append((key == "allow", normalize_path(value)))
            elif key == "crawl-delay":
                with contextlib.suppress(ValueError):
                    delay = float(value)
                    if delay >= 0:
                        current.crawl_delay = max(current.crawl_delay or 0.0, delay)
            elif key == "request-rate":
                m = re.fullmatch(r"(\d+)\s*/\s*(\d+)\s*([smhd]?)", value.strip().lower())
                if m and int(m.group(1)) > 0:
                    unit = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(3)]
                    delay = int(m.group(2)) * unit / int(m.group(1))
                    current.crawl_delay = max(current.crawl_delay or 0.0, delay)

    # ------------------------------------------------------------------ group selection
    def _groups_for(self, user_agent: str) -> tuple[list[_Group], list[_Group]]:
        """``(governing, extra)``: the RFC groups for this agent, and sloppy-match groups
        that may only add restrictions."""
        token = product_token(user_agent)
        exact = [g for g in self.groups if token and token in g.agents]
        star = [g for g in self.groups if "*" in g.agents]
        governing = exact or star
        extra = [
            g
            for g in self.groups
            if g not in governing
            and any(a != "*" and len(a) >= 3 and a in token for a in g.agents)
        ]
        return governing, extra

    def crawl_delay(self, user_agent: str) -> float | None:
        governing, extra = self._groups_for(user_agent)
        delays = [g.crawl_delay for g in (*governing, *extra) if g.crawl_delay is not None]
        return max(delays) if delays else None

    # ------------------------------------------------------------------ matching
    @staticmethod
    def _decide(rules: list[tuple[bool, str]], path: str) -> bool:
        best_len = -1
        best_allow = True
        for allow, pattern in rules:
            if _pattern_to_regex(pattern).match(path):
                plen = len(pattern)
                if plen > best_len or (plen == best_len and allow):
                    best_len, best_allow = plen, allow
        return best_allow

    def allowed(self, user_agent: str, url: str) -> bool:
        parts = urlsplit(url)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        path = normalize_path(path)
        if path == "/robots.txt" or path.startswith("/robots.txt?"):
            return True
        governing, extra = self._groups_for(user_agent)
        merged = [rule for g in governing for rule in g.rules]
        if not self._decide(merged, path):
            return False
        return all(self._decide(g.rules, path) for g in extra)
