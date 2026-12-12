"""A small RFC 9309 robots.txt matcher.

The standard library's ``urllib.robotparser`` applies rules in file order and has no
wildcard support, which gives wrong answers on real career sites, e.g.::

    Disallow: /            # careers.teva: everything is off limits ...
    Allow: /api/apply      # ... except the public job API   (longest match must win)

    Disallow: */apply      # Phenom sites: wildcard rules

This implementation follows RFC 9309: the group with the most specific matching
``User-agent`` token applies (else ``*``); among matching rules the longest pattern wins and
``Allow`` wins ties; ``*`` matches any sequence and ``$`` anchors the end.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[bool, str]] = field(default_factory=list)  # (allow, pattern)
    crawl_delay: float | None = None


def _pattern_to_regex(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    body = ".*".join(re.escape(part) for part in pattern.split("*"))
    return re.compile(body + ("$" if anchored else ""))


class RobotsRules:
    """Parsed robots.txt with ``allowed(user_agent, url)``."""

    def __init__(self, text: str) -> None:
        self.groups: list[_Group] = []
        self.sitemaps: list[str] = []
        self._parse(text)

    def _parse(self, text: str) -> None:
        current: _Group | None = None
        last_was_agent = False
        for raw_line in text.lstrip("﻿").splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if current is None or not last_was_agent:
                    current = _Group()
                    self.groups.append(current)
                current.agents.append(value.lower())
                last_was_agent = True
                continue
            last_was_agent = False
            if key == "sitemap":
                self.sitemaps.append(value)
            elif current is None:
                continue
            elif key in ("allow", "disallow"):
                if value:  # an empty Disallow means "allow everything"
                    current.rules.append((key == "allow", value))
            elif key == "crawl-delay":
                with contextlib.suppress(ValueError):
                    current.crawl_delay = float(value)

    def _group_for(self, user_agent: str) -> _Group | None:
        token = re.split(r"[/\s(]", user_agent.strip(), maxsplit=1)[0].lower()
        best: tuple[int, _Group] | None = None
        star: _Group | None = None
        for g in self.groups:
            for agent in g.agents:
                if agent == "*":
                    star = star or g
                elif agent and agent in token and (best is None or len(agent) > best[0]):
                    best = (len(agent), g)
        return best[1] if best else star

    def crawl_delay(self, user_agent: str) -> float | None:
        g = self._group_for(user_agent)
        return g.crawl_delay if g else None

    def allowed(self, user_agent: str, url: str) -> bool:
        parts = urlsplit(url)
        path = unquote(parts.path) or "/"
        if parts.query:
            path += "?" + parts.query
        if path.startswith("/robots.txt"):
            return True
        g = self._group_for(user_agent)
        if g is None:
            return True
        best_len = -1
        best_allow = True
        for allow, pattern in g.rules:
            if _pattern_to_regex(unquote(pattern)).match(path):
                plen = len(pattern)
                if plen > best_len or (plen == best_len and allow):
                    best_len, best_allow = plen, allow
        return best_allow
