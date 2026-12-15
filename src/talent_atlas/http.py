"""Polite HTTP client.

Every network request in the project goes through :class:`PoliteClient`, which enforces:

* a descriptive ``User-Agent`` with a contact URL;
* robots.txt (fetched once per host per run and cached; RFC 9309 semantics), checked for
  every URL **including every redirect target**: redirects are followed by this client, one
  hop at a time (never by the transport), so a redirect to another host is rate-limited and
  robots-checked like any other request;
* a per-host minimum interval between requests (default: one request every 2 s; a larger
  robots.txt ``Crawl-delay`` is honoured in full, and a host asking for more than
  ``max_crawl_delay_s`` is not crawled at all rather than crawled faster than it asked);
* bounded retries with exponential backoff + full jitter on 429 / 5xx / network errors,
  honouring ``Retry-After``;
* block detection: 403, repeated 429, an HTML page where JSON was expected, or a bot-challenge
  interstitial served with HTTP 200 raise :class:`Blocked`. Being blocked is a signal to stop, **never** to evade: there is no
  proxy / IP-rotation / header-spoofing support in this project, by design;
* a hard request budget per run (``BudgetExceeded`` once it is spent);
* a per-company circuit breaker that opens after too many consecutive failures.

The actual I/O is delegated to a :class:`Transport`, so tests and the offline demo can
replay recorded fixtures without touching the network.
"""

from __future__ import annotations

import email.utils
import json as json_lib
import logging
import random
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit

from talent_atlas.robots import RobotsRules

log = logging.getLogger(__name__)

DEFAULT_USER_AGENT = (
    "PharmaTalentAtlasBot/0.1 (+https://github.com/EmmaZhao422/pharma-talent-atlas; "
    "academic research; public job postings only)"
)
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECTS = 5  # RFC 9309 asks crawlers to follow at least five hops for robots.txt

# Bot-challenge interstitials that arrive with HTTP 200 (or any status). Markers are specific
# strings of the challenge pages themselves; ordinary career pages mention "captcha" in their
# widget configuration all the time, so generic words are deliberately not used.
_CHALLENGE_MARKERS = re.compile(
    rb"<title>\s*(?:Just a moment\.\.\.|Attention Required!|Access Denied|Pardon Our Interruption|"
    rb"Security Check|Are you a robot\?|Bot Verification|Human Verification|Request Rejected|"
    rb"ERROR: The request could not be satisfied|Robot Check)[^<]{0,40}</title>|"
    rb"window\._cf_chl_opt|/cdn-cgi/challenge-platform/|cf-browser-verification|"
    rb"Incapsula incident ID|_Incapsula_Resource|"
    rb"captcha-delivery\.com|"  # DataDome
    rb"id=\"px-captcha\"|/px/client/main\.min\.js|"  # PerimeterX / HUMAN
    rb"aws-waf-token|awswaf\.com/|"
    rb"Enable JavaScript and cookies to continue",
    re.I,
)


def looks_like_challenge(resp: Response) -> bool:
    """True if a response is a bot-challenge / block interstitial rather than content."""
    if resp.headers.get("cf-mitigated", "").lower() == "challenge":
        return True
    body = resp.content
    if len(body) > 200_000:
        return False
    head = body[:4000].lstrip().lower()
    if not (head.startswith((b"<!doctype html", b"<html")) or b"<title" in head):
        return False
    if b"JobPosting" in body or b"<urlset" in body or b"<sitemapindex" in body:
        return False  # real content that merely embeds a challenge script
    return bool(_CHALLENGE_MARKERS.search(body[:60_000]))


class HttpError(Exception):
    """Non-retryable HTTP failure, or retries exhausted."""

    def __init__(self, message: str, status: int | None = None, url: str | None = None):
        super().__init__(message)
        self.status = status
        self.url = url


class RobotsDisallowed(HttpError):
    """robots.txt forbids this URL for our user agent."""


class Blocked(HttpError):
    """The host is refusing us (403, persistent 429, or an HTML challenge page).

    Callers must treat this as "no information about postings", not as "zero postings".
    """


class BudgetExceeded(HttpError):
    """The per-run request budget is spent."""


class CircuitOpen(HttpError):
    """Too many consecutive failures; the client refuses further requests."""


@dataclass
class Response:
    """Minimal, transport-independent HTTP response."""

    status: int
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    content: bytes = b""

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json_lib.loads(self.content)

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


class Transport(Protocol):
    """Anything that can perform one HTTP exchange. May raise ``OSError`` on network failure."""

    def send(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        json: Any | None = None,
        timeout: float = 30.0,
    ) -> Response: ...


class RequestsTransport:
    """Real network transport built on ``requests`` (imported lazily)."""

    def __init__(self) -> None:
        import requests

        self._session = requests.Session()

    def send(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        json: Any | None = None,
        timeout: float = 30.0,
    ) -> Response:
        import requests

        try:
            # redirects are followed by PoliteClient (robots + rate limit per hop), never here
            r = self._session.request(
                method, url, headers=dict(headers), json=json, timeout=timeout, allow_redirects=False
            )
        except requests.RequestException as exc:  # normalise to OSError for the client
            raise OSError(str(exc)) from exc
        return Response(
            status=r.status_code,
            url=str(r.url),
            headers={k.lower(): v for k, v in r.headers.items()},
            content=r.content,
        )


@dataclass
class ClientStats:
    requests: int = 0
    retries: int = 0
    http_errors: int = 0
    robots_blocked: int = 0
    blocked: int = 0
    redirects: int = 0
    by_status: dict[int, int] = field(default_factory=dict)


@dataclass
class RunBudget:
    """One request counter shared by every client of a crawl process: the cap on what a whole
    run may send, whatever the per-company budgets add up to. ``limit`` 0 means no cap."""

    limit: int = 0
    spent: int = 0

    @property
    def exhausted(self) -> bool:
        return self.limit > 0 and self.spent >= self.limit

    @property
    def remaining(self) -> int | None:
        return max(0, self.limit - self.spent) if self.limit > 0 else None


@dataclass
class ClientConfig:
    user_agent: str = DEFAULT_USER_AGENT
    min_interval_s: float = 2.0  # per host; at most one request every two seconds
    max_retries: int = 4
    max_block_retries: int = 1  # a 429 is retried at most this many times, then -> Blocked
    throttle_wait_s: float = 30.0  # minimum pause before retrying a 429 (or Retry-After)
    backoff_base_s: float = 2.0
    backoff_cap_s: float = 60.0
    timeout_s: float = 30.0
    request_budget: int = 2500  # hard cap on requests per client (= per company run)
    breaker_threshold: int = 6  # consecutive failed requests before the circuit opens
    # A robots.txt Crawl-delay is honoured in full. A host that asks for more than this many
    # seconds between requests is not crawled at all (RobotsDisallowed): crawling it faster
    # than it asked would break the politeness promise.
    max_crawl_delay_s: float = 60.0
    # Shared across all clients of one process (see RunBudget); None = no run-wide cap.
    run_budget: RunBudget | None = None


class PoliteClient:
    """Rate-limited, robots-aware, retrying HTTP client. One instance per company per run."""

    def __init__(
        self,
        transport: Transport,
        config: ClientConfig | None = None,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
    ) -> None:
        self.transport = transport
        self.config = config or ClientConfig()
        self.stats = ClientStats()
        self._sleep = sleep
        self._clock = clock
        self._rng = rng or random.Random()
        self._last_request_at: dict[str, float] = {}
        self._robots: dict[str, RobotsRules | None] = {}
        self._consecutive_failures = 0
        self._crawl_delay: dict[str, float] = {}  # per host, as applied
        self._crawl_delay_asked: dict[str, float] = {}  # per host, as robots.txt asked

    # ------------------------------------------------------------------ public API
    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> Response:
        return self.request("GET", url, headers=headers)

    def post_json(
        self, url: str, payload: Any, *, headers: Mapping[str, str] | None = None
    ) -> Response:
        return self.request("POST", url, json=payload, headers=headers)

    def get_json(self, url: str, *, headers: Mapping[str, str] | None = None) -> Any:
        hdrs = {"Accept": "application/json", **(headers or {})}
        return self._parse_json(self.get(url, headers=hdrs))

    def post_for_json(
        self, url: str, payload: Any, *, headers: Mapping[str, str] | None = None
    ) -> Any:
        return self._parse_json(self.post_json(url, payload, headers=headers))

    def _parse_json(self, resp: Response) -> Any:
        try:
            return resp.json()
        except ValueError as exc:
            head = resp.content[:200].lstrip().lower()
            if head.startswith((b"<!doctype html", b"<html")):
                self.stats.blocked += 1
                raise Blocked(
                    f"HTML page where JSON was expected from {resp.url} (challenge/block page)",
                    resp.status,
                    resp.url,
                ) from exc
            raise HttpError(f"invalid JSON from {resp.url}", resp.status, resp.url) from exc

    @property
    def budget_remaining(self) -> int:
        return max(0, self.config.request_budget - self.stats.requests)

    def request(
        self,
        method: str,
        url: str,
        *,
        json: Any | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Response:
        """Perform one logical request (with retries). Raises :class:`HttpError` subclasses."""
        if self._consecutive_failures >= self.config.breaker_threshold:
            raise CircuitOpen(
                f"circuit open after {self._consecutive_failures} consecutive failures", url=url
            )
        self._check_robots(url)

        hdrs = {"User-Agent": self.config.user_agent, "Accept-Language": "en-US,en;q=0.8"}
        if json is not None:
            hdrs["Content-Type"] = "application/json"
            hdrs.setdefault("Accept", "application/json")
        hdrs.update(headers or {})

        last_error = "unknown error"
        last_status: int | None = None
        throttled = 0
        for attempt in range(self.config.max_retries + 1):
            resp: Response | None = None
            try:
                resp = self._send_once(method, url, hdrs, json)
            except BudgetExceeded:
                raise
            except OSError as exc:
                last_error, last_status = f"network error: {exc}", None
            if resp is not None and resp.status in REDIRECT_STATUS:
                resp = self._follow_redirects(method, url, hdrs, resp)
            if resp is not None:
                if looks_like_challenge(resp) and resp.status != 429:
                    self.stats.blocked += 1
                    self.stats.http_errors += 1
                    self._consecutive_failures += 1
                    raise Blocked(
                        f"bot-challenge page (HTTP {resp.status}) from {resp.url}: host is refusing us",
                        resp.status, resp.url,
                    )
                if resp.ok:
                    self._consecutive_failures = 0
                    return resp
                last_error, last_status = f"HTTP {resp.status}", resp.status
                if resp.status == 429:
                    throttled += 1
                if resp.status == 403 or throttled > self.config.max_block_retries:
                    self.stats.blocked += 1
                    self.stats.http_errors += 1
                    self._consecutive_failures += 1
                    raise Blocked(f"{last_error} for {url}: host is refusing us", resp.status, url)
                if resp.status not in RETRYABLE_STATUS:
                    self.stats.http_errors += 1
                    self._consecutive_failures += 1
                    raise HttpError(f"{last_error} for {url}", resp.status, url)
            if attempt < self.config.max_retries:
                self.stats.retries += 1
                self._sleep(self._backoff_delay(attempt, resp))
        self.stats.http_errors += 1
        self._consecutive_failures += 1
        raise HttpError(f"{last_error} for {url} after retries", last_status, url)

    def _check_robots(self, url: str) -> None:
        if not self.allowed_by_robots(url):
            self.stats.robots_blocked += 1
            raise RobotsDisallowed(f"robots.txt disallows {url}", url=url)
        netloc = urlsplit(url).netloc
        asked = self._crawl_delay_asked.get(netloc, 0.0)
        if asked > self.config.max_crawl_delay_s:
            self.stats.robots_blocked += 1
            raise RobotsDisallowed(
                f"robots.txt of {netloc} asks for a crawl delay of {asked:g} s, above the "
                f"{self.config.max_crawl_delay_s:g} s this crawler is configured to wait: not crawling",
                url=url,
            )

    def _follow_redirects(
        self, method: str, url: str, headers: Mapping[str, str], resp: Response
    ) -> Response:
        """Follow up to ``MAX_REDIRECTS`` hops by hand: every target is robots-checked,
        rate-limited per host and counted against the budget. Only GET is redirected; a
        redirected POST (never expected from a job API) is an error."""
        if method != "GET":
            raise HttpError(f"unexpected HTTP {resp.status} redirect for {method} {url}", resp.status, url)
        current = url
        for _ in range(MAX_REDIRECTS):
            location = resp.headers.get("location")
            if not location:
                return resp
            target = urljoin(current, location)
            if urlsplit(target).scheme not in ("http", "https"):
                raise HttpError(f"redirect from {current} to unsupported URL {target!r}", resp.status, current)
            self._check_robots(target)
            self.stats.redirects += 1
            current = target
            resp = self._send_once("GET", current, headers, None)
            if resp.status not in REDIRECT_STATUS:
                return resp
        raise HttpError(f"more than {MAX_REDIRECTS} redirects starting at {url}", resp.status, url)

    # ------------------------------------------------------------------ robots.txt
    def allowed_by_robots(self, url: str) -> bool:
        parts = urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._robots:
            self._robots[host] = self._load_robots(host)
        rules = self._robots[host]
        if rules is None:
            return True
        return rules.allowed(self.config.user_agent, url)

    def robots_sitemaps(self, url: str) -> list[str]:
        """Sitemaps advertised in the robots.txt of ``url``'s host (may be empty)."""
        parts = urlsplit(url)
        self.allowed_by_robots(url)
        rules = self._robots.get(f"{parts.scheme}://{parts.netloc}")
        return list(rules.sitemaps) if rules else []

    def _load_robots(self, host: str) -> RobotsRules | None:
        """Fetch and parse robots.txt.

        RFC 9309: 4xx ("unavailable") -> no restrictions; 5xx / unreachable -> assume complete
        disallow for this run. We are stricter for 403 and 429: those mean the host is
        refusing *us*, so the whole host is treated as gated (:class:`Blocked`).
        """
        robots_url = f"{host}/robots.txt"
        deny_all = RobotsRules("User-agent: *\nDisallow: /")
        ua = {"User-Agent": self.config.user_agent}
        try:
            resp = self._send_once("GET", robots_url, ua, None)
            hops = 0
            while resp.status in REDIRECT_STATUS and resp.headers.get("location") and hops < MAX_REDIRECTS:
                # robots.txt itself may always be fetched, also from the host it redirects to
                robots_url = urljoin(robots_url, resp.headers["location"])
                resp = self._send_once("GET", robots_url, ua, None)
                hops += 1
        except BudgetExceeded:
            raise
        except OSError as exc:
            log.warning("robots.txt unreachable for %s (%s): treating as disallow", host, exc)
            return deny_all
        if resp.status in (403, 429) or looks_like_challenge(resp):
            self.stats.blocked += 1
            raise Blocked(f"HTTP {resp.status} for {robots_url}: host is refusing us",
                          resp.status, robots_url)
        if resp.status in REDIRECT_STATUS:
            log.warning("robots.txt of %s redirects more than %d times: treating as disallow", host, MAX_REDIRECTS)
            return deny_all
        if 400 <= resp.status < 500:
            return None
        if not resp.ok:
            log.warning("robots.txt HTTP %s for %s: treating as disallow", resp.status, host)
            return deny_all
        rules = RobotsRules(resp.text)
        delay = rules.crawl_delay(self.config.user_agent)
        if delay:
            netloc = urlsplit(host).netloc
            self._crawl_delay_asked[netloc] = float(delay)
            self._crawl_delay[netloc] = float(delay)
        return rules

    # ------------------------------------------------------------------ internals
    def _send_once(
        self, method: str, url: str, headers: Mapping[str, str], json: Any | None
    ) -> Response:
        if self.stats.requests >= self.config.request_budget:
            raise BudgetExceeded(
                f"request budget of {self.config.request_budget} exhausted", url=url
            )
        run_budget = self.config.run_budget
        if run_budget is not None:
            if run_budget.exhausted:
                raise BudgetExceeded(
                    f"run-wide request budget of {run_budget.limit} exhausted", url=url
                )
            run_budget.spent += 1
        netloc = urlsplit(url).netloc
        interval = max(self.config.min_interval_s, self._crawl_delay.get(netloc, 0.0))
        last = self._last_request_at.get(netloc)
        if last is not None:
            wait = interval - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)
        self.stats.requests += 1
        self._last_request_at[netloc] = self._clock()
        resp = self.transport.send(
            method, url, headers=headers, json=json, timeout=self.config.timeout_s
        )
        self.stats.by_status[resp.status] = self.stats.by_status.get(resp.status, 0) + 1
        return resp

    def _backoff_delay(self, attempt: int, resp: Response | None) -> float:
        """Exponential backoff with full jitter; ``Retry-After`` (seconds) is a lower bound."""
        ceiling = min(self.config.backoff_cap_s, self.config.backoff_base_s * (2**attempt))
        delay = self._rng.uniform(0, ceiling)
        if resp is not None:
            retry_after = resp.headers.get("retry-after", "")
            if resp.status == 429:
                delay += self.config.throttle_wait_s
            wait = _retry_after_seconds(retry_after)
            if wait is not None:
                delay = max(delay, min(wait, 4 * self.config.backoff_cap_s))
        return delay


def _retry_after_seconds(value: str) -> float | None:
    """``Retry-After`` is either delta-seconds or an HTTP-date (RFC 9110 section 10.2.3)."""
    value = value.strip()
    if not value:
        return None
    if value.isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, when.timestamp() - time.time())


# ---------------------------------------------------------------------- test transports
Handler = Callable[[str, str, Any | None], Response | None]


class FakeTransport:
    """In-memory transport for tests and the offline demo.

    ``routes`` maps ``(METHOD, url)`` to a :class:`Response`, bytes/str/dict body, or a list
    of those (consumed in order; the last one repeats). ``handlers`` are tried first and may
    implement dynamic behaviour (e.g. Workday pagination). robots.txt defaults to 404
    (= no restrictions) unless a route is registered.
    """

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], list[Any]] = {}
        self.handlers: list[Handler] = []
        self.calls: list[tuple[str, str, Any | None]] = []

    def add(self, method: str, url: str, *bodies: Any) -> None:
        self.routes.setdefault((method.upper(), url), []).extend(bodies)

    def add_handler(self, handler: Handler) -> None:
        self.handlers.append(handler)

    @staticmethod
    def _coerce(body: Any, url: str) -> Response:
        if isinstance(body, Response):
            return body
        if isinstance(body, BaseException):
            raise body
        if isinstance(body, dict | list):
            return Response(200, url, {"content-type": "application/json"},
                            json_lib.dumps(body).encode())
        if isinstance(body, str):
            body = body.encode()
        return Response(200, url, {}, body)

    def send(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        json: Any | None = None,
        timeout: float = 30.0,
    ) -> Response:
        self.calls.append((method.upper(), url, json))
        for handler in self.handlers:
            out = handler(method.upper(), url, json)
            if out is not None:
                return out
        queue = self.routes.get((method.upper(), url))
        if queue:
            body = queue.pop(0) if len(queue) > 1 else queue[0]
            return self._coerce(body, url)
        return Response(404, url, {}, b"not found")


def instant_client(transport: Transport, **overrides: Any) -> PoliteClient:
    """A PoliteClient that never sleeps: for tests and offline replays only."""
    cfg = ClientConfig(**{"min_interval_s": 0.0, **overrides})
    return PoliteClient(transport, cfg, sleep=lambda _s: None, rng=random.Random(0))
