from __future__ import annotations

import random

import pytest

from talent_atlas.http import (
    Blocked,
    BudgetExceeded,
    CircuitOpen,
    ClientConfig,
    FakeTransport,
    HttpError,
    PoliteClient,
    Response,
    RobotsDisallowed,
    instant_client,
)
from talent_atlas.robots import RobotsRules

UA = "PharmaTalentAtlasBot/0.1 (+https://example.org)"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(transport: FakeTransport, **cfg) -> tuple[PoliteClient, FakeClock]:
    clock = FakeClock()
    client = PoliteClient(
        transport, ClientConfig(**cfg), sleep=clock.sleep, clock=clock.clock, rng=random.Random(1)
    )
    return client, clock


# ---------------------------------------------------------------- robots (real files)
def test_robots_teva_longest_match_allows_api(fixtures_dir):
    # real robots.txt of www.careers.teva (2026-12-12): "Disallow: /" + "Allow: /api/apply"
    rules = RobotsRules((fixtures_dir / "robots/teva_robots.txt").read_text())
    assert rules.allowed(UA, "https://www.careers.teva/api/apply/v2/jobs?domain=tevapharm.com")
    assert rules.allowed(UA, "https://www.careers.teva/careers/job/1")
    assert not rules.allowed(UA, "https://www.careers.teva/internal/admin")
    assert rules.sitemaps == ["https://www.careers.teva/careers/sitemap_index.xml?domain=tevapharm.com"]


def test_robots_phenom_wildcards(fixtures_dir):
    rules = RobotsRules((fixtures_dir / "robots/emd_robots.txt").read_text())
    assert rules.allowed(UA, "https://careers.emdgroup.com/us/en/job/304806/Process-Engineer-II")
    assert not rules.allowed(UA, "https://careers.emdgroup.com/us/en/apply?jobSeqNo=1")
    assert len(rules.sitemaps) == 2


def test_robots_smartrecruiters_api_disallows_everyone_but_linkedin(fixtures_dir):
    rules = RobotsRules((fixtures_dir / "robots/smartrecruiters_api_robots.txt").read_text())
    url = "https://api.smartrecruiters.com/v1/companies/AbbVie/postings"
    assert not rules.allowed(UA, url)
    assert rules.allowed("LinkedInBot/1.0", url)


def test_robots_workday_vertex_allows_cxs_api(fixtures_dir):
    rules = RobotsRules((fixtures_dir / "workday/vertex_robots.txt").read_text())
    assert rules.allowed(UA, "https://vrtx.wd501.myworkdayjobs.com/wday/cxs/vrtx/Vertex_Careers/jobs")
    assert not rules.allowed(UA, "https://vrtx.wd501.myworkdayjobs.com/refreshFacet/x")


def test_robots_specific_agent_group_end_anchor_and_crawl_delay():
    rules = RobotsRules(
        "User-agent: *\nDisallow: /private\nCrawl-delay: 5\n\n"
        "User-agent: pharmatalentatlasbot\nDisallow: /*.pdf$\nAllow: /private/ok\n"
    )
    assert rules.allowed(UA, "https://x.org/private/ok")
    assert rules.allowed(UA, "https://x.org/private")  # our own group has no such rule
    assert not rules.allowed(UA, "https://x.org/a/b.pdf")
    assert rules.allowed(UA, "https://x.org/a/b.pdf?x=1")
    assert rules.crawl_delay("SomeOtherBot") == 5.0


# ---------------------------------------------------------------- polite client
def test_rate_limit_spaces_requests_per_host():
    t = FakeTransport()
    t.add("GET", "https://a.org/1", "ok")
    t.add("GET", "https://a.org/2", "ok")
    t.add("GET", "https://b.org/1", "ok")
    client, clock = make_client(t, min_interval_s=2.0)
    client.get("https://a.org/1")
    client.get("https://a.org/2")
    client.get("https://b.org/1")
    # robots.txt (404 = no restrictions) counts as a request to the host and is spaced too
    assert all(s == pytest.approx(2.0) for s in clock.sleeps)
    assert len(clock.sleeps) == 3  # a: robots->1->2 (2 waits), b: robots->1 (1 wait)
    assert client.stats.requests == 5


def test_crawl_delay_from_robots_overrides_shorter_interval():
    t = FakeTransport()
    t.add("GET", "https://a.org/robots.txt", "User-agent: *\nCrawl-delay: 5\n")
    t.add("GET", "https://a.org/1", "ok")
    client, clock = make_client(t, min_interval_s=1.0)
    client.get("https://a.org/1")
    assert clock.sleeps == [pytest.approx(5.0)]


def test_user_agent_is_descriptive_and_sent():
    seen = {}

    class Spy(FakeTransport):
        def send(self, method, url, *, headers, json=None, timeout=30.0):
            seen.update(headers)
            return super().send(method, url, headers=headers, json=json, timeout=timeout)

    t = Spy()
    t.add("GET", "https://a.org/1", "ok")
    instant_client(t).get("https://a.org/1")
    assert "PharmaTalentAtlasBot" in seen["User-Agent"] and "github.com/EmmaZhao422" in seen["User-Agent"]


def test_retries_5xx_then_succeeds():
    t = FakeTransport()
    t.add("GET", "https://a.org/1", Response(503, "https://a.org/1"), Response(502, "https://a.org/1"), "ok")
    client, clock = make_client(t, min_interval_s=0.0)
    assert client.get("https://a.org/1").text == "ok"
    assert client.stats.retries == 2 and len(clock.sleeps) == 2


def test_network_error_is_retried_then_raises_http_error():
    t = FakeTransport()
    t.add("GET", "https://a.org/1", OSError("connection reset"))
    client, _ = make_client(t, min_interval_s=0.0, max_retries=2)
    with pytest.raises(HttpError, match="network error"):
        client.get("https://a.org/1")
    assert client.stats.retries == 2


def test_404_is_not_retried():
    client, _ = make_client(FakeTransport(), min_interval_s=0.0)
    with pytest.raises(HttpError) as exc:
        client.get("https://a.org/missing")
    assert exc.value.status == 404 and client.stats.retries == 0


def test_429_backs_off_once_then_reports_blocked(fixtures_dir):
    # the real Workday "Security Check" interstitial recorded on 2026-12-12
    page = (fixtures_dir / "workday/challenge_429_page.html").read_bytes()
    t = FakeTransport()
    url = "https://x.wd1.myworkdayjobs.com/wday/cxs/x/y/jobs"
    t.add("POST", url, Response(429, url, {"content-type": "text/html"}, page))
    client, clock = make_client(t, min_interval_s=0.0)
    with pytest.raises(Blocked) as exc:
        client.post_for_json(url, {})
    assert exc.value.status == 429
    # exactly one retry, and it waited at least the 30 s throttle pause
    assert client.stats.retries == 1 and clock.sleeps[-1] >= 30.0
    assert client.stats.blocked == 1


def test_retry_after_header_is_honoured():
    t = FakeTransport()
    url = "https://a.org/1"
    t.add("GET", url, Response(429, url, {"retry-after": "120"}), "ok")
    client, clock = make_client(t, min_interval_s=0.0)
    assert client.get(url).text == "ok"
    assert clock.sleeps[-1] >= 120.0


def test_403_is_blocked_immediately():
    t = FakeTransport()
    t.add("GET", "https://a.org/1", Response(403, "https://a.org/1"))
    client, _ = make_client(t, min_interval_s=0.0)
    with pytest.raises(Blocked):
        client.get("https://a.org/1")
    assert client.stats.retries == 0


def test_html_challenge_with_status_200_is_blocked_when_json_expected():
    t = FakeTransport()
    t.add("GET", "https://a.org/api", "<!DOCTYPE html><html><body>Please enable JavaScript</body></html>")
    with pytest.raises(Blocked, match="HTML page where JSON was expected"):
        instant_client(t).get_json("https://a.org/api")


def test_robots_429_means_host_is_gated():
    t = FakeTransport()
    t.add("GET", "https://a.org/robots.txt", Response(429, "https://a.org/robots.txt"))
    t.add("GET", "https://a.org/1", "ok")
    with pytest.raises(Blocked):
        instant_client(t).get("https://a.org/1")
    assert ("GET", "https://a.org/1", None) not in t.calls  # the page itself was never requested


def test_robots_disallow_prevents_the_request():
    t = FakeTransport()
    t.add("GET", "https://a.org/robots.txt", "User-agent: *\nDisallow: /services/\n")
    t.add("GET", "https://a.org/services/rss/job/", "feed")
    client = instant_client(t)
    with pytest.raises(RobotsDisallowed):
        client.get("https://a.org/services/rss/job/")
    assert [c[1] for c in t.calls] == ["https://a.org/robots.txt"]


def test_robots_5xx_is_treated_as_disallow_and_cached():
    t = FakeTransport()
    t.add("GET", "https://a.org/robots.txt", Response(500, "https://a.org/robots.txt"))
    client = instant_client(t)
    for _ in range(2):
        with pytest.raises(RobotsDisallowed):
            client.get("https://a.org/1")
    assert len(t.calls) == 1  # robots fetched once


def test_request_budget_is_a_hard_cap():
    t = FakeTransport()
    for i in range(10):
        t.add("GET", f"https://a.org/{i}", "ok")
    client = instant_client(t, request_budget=4)  # robots + 3 pages
    for i in range(3):
        client.get(f"https://a.org/{i}")
    with pytest.raises(BudgetExceeded):
        client.get("https://a.org/3")
    assert client.stats.requests == 4 and client.budget_remaining == 0


def test_circuit_breaker_opens_after_consecutive_failures():
    client = instant_client(FakeTransport(), breaker_threshold=3)
    for i in range(3):
        with pytest.raises(HttpError):
            client.get(f"https://a.org/missing{i}")
    with pytest.raises(CircuitOpen):
        client.get("https://a.org/other")
