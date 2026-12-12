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


# ================================================================== review round 1 additions
# Real robots.txt files fetched once each on 2026-12-12 (curl, default User-Agent) from hosts
# the crawler covers. They exercise: Allow:/ plus wildcard Disallow (AbbVie), a BOM and a
# comment-only preamble (J&J), a group with no rules (AstraZeneca), plain directory rules
# (Novo Nordisk / SuccessFactors), "Disallow: /" with Allow exceptions and "Allow: /$" (BMS /
# Eightfold), leading-wildcard rules and a second rule block after a blank line (Roche /
# Phenom), and several per-agent groups with Crawl-delay (Novartis).
def _robots(fixtures_dir, name):
    return RobotsRules((fixtures_dir / f"robots/{name}_robots.txt").read_text(encoding="utf-8"))


def test_real_robots_abbvie_wildcard_disallow_beats_allow_root(fixtures_dir):
    r = _robots(fixtures_dir, "abbvie")
    job = "https://careers.abbvie.com/en/job/senior-principal-research-scientist-in-north-chicago-il-jid-25723"
    assert r.allowed(UA, job)
    assert r.allowed(UA, "https://careers.abbvie.com/sitemap.xml")
    assert not r.allowed(UA, "https://careers.abbvie.com/jobs?page=2")  # "Disallow: /jobs?*"
    assert r.allowed(UA, "https://careers.abbvie.com/jobs")  # the pattern needs the "?"
    assert not r.allowed(UA, "https://careers.abbvie.com/recruitersearch/x")
    assert not r.allowed(UA, "https://careers.abbvie.com/login")


def test_real_robots_jnj_bom_and_comment_preamble(fixtures_dir):
    r = _robots(fixtures_dir, "jnj")
    assert r.groups and r.groups[0].agents == ["*"]
    assert r.allowed(UA, "https://www.careers.jnj.com/en/jobs/r-112060/executive-director/")
    assert r.sitemaps == ["https://www.careers.jnj.com/sitemap.xml"]


def test_real_robots_astrazeneca_group_without_rules_allows(fixtures_dir):
    r = _robots(fixtures_dir, "astrazeneca")
    assert r.allowed(UA, "https://careers.astrazeneca.com/job/boston/scientist/7684/1")
    assert r.crawl_delay(UA) is None


def test_real_robots_novonordisk_services_feed_is_off_limits(fixtures_dir):
    r = _robots(fixtures_dir, "novonordisk")
    assert r.allowed(UA, "https://careers.novonordisk.com/job/Bagsv%C3%A6rd-Scientist/1465652933/")
    assert r.allowed(UA, "https://careers.novonordisk.com/sitemap.xml")
    assert not r.allowed(UA, "https://careers.novonordisk.com/services/rss/job/")
    assert not r.allowed(UA, "https://careers.novonordisk.com/talentcommunity/apply/1465652933/")


def test_real_robots_bms_disallow_all_with_allow_exceptions(fixtures_dir):
    r = _robots(fixtures_dir, "bms")
    assert r.allowed(UA, "https://jobs.bms.com/api/pcsx/search?domain=bms.com&query=&location=&start=0")
    assert r.allowed(UA, "https://jobs.bms.com/api/pcsx/position_details?position_id=1&domain=bms.com&hl=en")
    assert r.allowed(UA, "https://jobs.bms.com/careers/job/137483323901")
    assert r.allowed(UA, "https://jobs.bms.com/")  # "Allow: /$"
    assert not r.allowed(UA, "https://jobs.bms.com/?x=1")  # ... which is anchored
    assert not r.allowed(UA, "https://jobs.bms.com/api/internal/users")
    assert not r.allowed(UA, "https://jobs.bms.com/admin")


def test_real_robots_roche_leading_wildcards_and_second_block(fixtures_dir):
    r = _robots(fixtures_dir, "roche")
    assert r.allowed(UA, "https://careers.roche.com/global/en/job/202512-131201/Principal-Scientist")
    assert not r.allowed(UA, "https://careers.roche.com/global/en/apply?jobSeqNo=ROCHGLOBAL1")
    # "*/glassdoor" stands in the second block (after a blank line): still the same group
    assert not r.allowed(UA, "https://careers.roche.com/global/en/glassdoor")
    assert not r.allowed(UA, "https://careers.roche.com/global/en/pxhomevisitor")
    assert len(r.sitemaps) == 6


def test_real_robots_novartis_per_agent_groups_and_crawl_delay(fixtures_dir):
    r = _robots(fixtures_dir, "novartis")
    job = "https://www.novartis.com/careers/career-search/job/details/req-10012345-scientist"
    assert r.allowed(UA, job)
    assert not r.allowed(UA, "https://www.novartis.com/search?q=x")
    assert not r.allowed(UA, "https://www.novartis.com/core/install.php")  # "Disallow: /core/"
    assert r.allowed(UA, "https://www.novartis.com/core/misc/drupal.js")  # longer "Allow: /core/*.js$"
    assert not r.allowed(UA, "https://www.novartis.com/de-de/some-FAQ-page")  # "/*FAQ*"
    # we are not GPTBot / bingbot / GoogleOther: their Crawl-delay is not ours ...
    assert r.crawl_delay(UA) is None
    assert r.crawl_delay("GPTBot/1.2") == 2.0
    # ... and a named bot's own group replaces "*" for that bot (RFC 9309 section 2.2.1)
    assert r.allowed("GPTBot/1.2", "https://www.novartis.com/search?q=x")
    assert not r.allowed("GoogleOther", "https://www.novartis.com/export/site-selector.json")


def test_robots_groups_for_the_same_agent_are_merged():
    # two "User-agent: *" blocks: the first version read only the first one
    r = RobotsRules("User-agent: *\nDisallow: /a\n\nUser-agent: Foo\nDisallow: /\n\nUser-agent: *\nDisallow: /b\n")
    assert not r.allowed(UA, "https://x.org/a/1")
    assert not r.allowed(UA, "https://x.org/b/1")
    assert r.allowed(UA, "https://x.org/c")


def test_robots_exact_product_token_not_substring_grants():
    # "atlas" is contained in our token. It must not be read as OUR group and so must not
    # grant us what "*" forbids ...
    r = RobotsRules("User-agent: *\nDisallow: /\n\nUser-agent: Atlas\nAllow: /\n")
    assert not r.allowed(UA, "https://x.org/jobs")
    # ... but a sloppy "bot" group that forbids something is honoured (stricter than the RFC)
    r = RobotsRules("User-agent: *\nAllow: /\n\nUser-agent: bot\nDisallow: /jobs\nCrawl-delay: 7\n")
    assert not r.allowed(UA, "https://x.org/jobs/1")
    assert r.allowed(UA, "https://x.org/about")
    assert r.crawl_delay(UA) == 7.0


def test_robots_sitemap_line_does_not_split_an_agent_run():
    r = RobotsRules("User-agent: *\nSitemap: https://x.org/s.xml\nUser-agent: BadBot\nDisallow: /private\n")
    assert not r.allowed(UA, "https://x.org/private/1")  # as Google's parser reads it


def test_robots_crawl_delay_request_rate_and_bad_values():
    assert RobotsRules("User-agent: *\nCrawl-delay: 2.5\n").crawl_delay(UA) == 2.5
    assert RobotsRules("User-agent: *\nRequest-rate: 1/10\n").crawl_delay(UA) == 10.0
    assert RobotsRules("User-agent: *\nRequest-rate: 6/1m\nCrawl-delay: 3\n").crawl_delay(UA) == 10.0
    assert RobotsRules("User-agent: *\nCrawl-delay: soon\n").crawl_delay(UA) is None


def test_robots_percent_encoding_is_normalised_but_reserved_escapes_are_kept():
    r = RobotsRules("User-agent: *\nDisallow: /a%2Fb\nDisallow: /caf%c3%a9\nDisallow: /%7Euser\n")
    assert not r.allowed(UA, "https://x.org/a%2Fb")
    assert r.allowed(UA, "https://x.org/a/b")  # "%2F" is not "/"
    assert not r.allowed(UA, "https://x.org/café")
    assert not r.allowed(UA, "https://x.org/caf%C3%A9/menu")
    assert not r.allowed(UA, "https://x.org/~user/")  # "%7E" is "~" (unreserved)


def test_robots_rules_before_any_agent_and_empty_disallow():
    r = RobotsRules("Disallow: /\nUser-agent: *\nDisallow:\n")
    assert r.allowed(UA, "https://x.org/anything")


# ---------------------------------------------------------------- gates can never look like content
def test_robots_403_cloudfront_page_means_gated(fixtures_dir):
    # the real answer www.jobs.abbott gave this review's one robots.txt request (HTTP 403)
    page = (fixtures_dir / "robots/abbott_robots_403_cloudfront.html").read_bytes()
    t = FakeTransport()
    t.add("GET", "https://www.jobs.abbott/robots.txt", Response(403, "https://www.jobs.abbott/robots.txt", {}, page))
    with pytest.raises(Blocked):
        instant_client(t).get("https://www.jobs.abbott/us/en/sitemap_index.xml")
    assert len(t.calls) == 1


@pytest.mark.parametrize(
    "body",
    [
        b"<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>cf</body></html>",
        b"<html><head><title>Access Denied</title></head><body>Reference #18.abc</body></html>",
        b"<html><head><title>Pardon Our Interruption</title></head><body></body></html>",
        b"<html><body>Request unsuccessful. Incapsula incident ID: 123-456</body></html>",
        b'<html><body><div id="px-captcha"></div></body></html>',
        b'<html><body><iframe src="https://geo.captcha-delivery.com/captcha/?x=1"></iframe></body></html>',
    ],
)
def test_challenge_page_with_http_200_is_blocked_for_html_routes_too(body):
    t = FakeTransport()
    t.add("GET", "https://a.org/sitemap.xml", Response(200, "https://a.org/sitemap.xml", {"content-type": "text/html"}, body))
    client = instant_client(t)
    with pytest.raises(Blocked, match="bot-challenge"):
        client.get("https://a.org/sitemap.xml")
    assert client.stats.blocked == 1


def test_challenge_served_as_robots_txt_is_blocked():
    t = FakeTransport()
    t.add("GET", "https://a.org/robots.txt", b"<html><head><title>Just a moment...</title></head></html>")
    t.add("GET", "https://a.org/1", "ok")
    with pytest.raises(Blocked):
        instant_client(t).get("https://a.org/1")
    assert [c[1] for c in t.calls] == ["https://a.org/robots.txt"]


def test_real_career_pages_are_not_mistaken_for_challenges(fixtures_dir):
    from talent_atlas.http import looks_like_challenge

    for rel in ("phenom/emd_job.html", "jsonld/abbvie_job.html", "successfactors/novonordisk_job.html",
                "successfactors/sunpharma_job.html", "jsonld/jnj_job_trimmed.html"):
        page = (fixtures_dir / rel).read_bytes()
        assert not looks_like_challenge(Response(200, "https://x.org/job", {}, page)), rel
    challenge = (fixtures_dir / "workday/challenge_429_page.html").read_bytes()
    assert looks_like_challenge(Response(429, "https://x.org/job", {}, challenge))


# ---------------------------------------------------------------- redirects
def test_redirect_target_is_checked_against_its_own_robots_txt():
    t = FakeTransport()
    t.add("GET", "https://a.org/job/1", Response(302, "https://a.org/job/1", {"location": "https://b.org/private/1"}))
    t.add("GET", "https://b.org/robots.txt", "User-agent: *\nDisallow: /private/\n")
    t.add("GET", "https://b.org/private/1", "secret")
    client = instant_client(t)
    with pytest.raises(RobotsDisallowed):
        client.get("https://a.org/job/1")
    assert ("GET", "https://b.org/private/1", None) not in t.calls


def test_redirect_is_followed_rate_limited_and_counted():
    t = FakeTransport()
    t.add("GET", "https://a.org/old", Response(301, "https://a.org/old", {"location": "/new"}))
    t.add("GET", "https://a.org/new", "moved here")
    client, clock = make_client(t, min_interval_s=2.0)
    resp = client.get("https://a.org/old")
    assert resp.text == "moved here" and resp.url == "https://a.org/new"
    assert client.stats.redirects == 1 and client.stats.requests == 3  # robots, old, new
    assert clock.sleeps == [pytest.approx(2.0), pytest.approx(2.0)]


def test_redirect_loop_and_post_redirect_are_errors():
    t = FakeTransport()
    t.add("GET", "https://a.org/loop", Response(302, "https://a.org/loop", {"location": "/loop"}))
    t.add("POST", "https://a.org/api", Response(302, "https://a.org/api", {"location": "/login"}))
    client = instant_client(t)
    with pytest.raises(HttpError, match="redirects"):
        client.get("https://a.org/loop")
    with pytest.raises(HttpError, match="unexpected HTTP 302 redirect"):
        client.post_json("https://a.org/api", {})


def test_robots_txt_redirect_is_followed():
    t = FakeTransport()
    t.add("GET", "https://a.org/robots.txt", Response(301, "https://a.org/robots.txt", {"location": "https://www.a.org/robots.txt"}))
    t.add("GET", "https://www.a.org/robots.txt", "User-agent: *\nDisallow: /x\n")
    t.add("GET", "https://a.org/x", "nope")
    with pytest.raises(RobotsDisallowed):
        instant_client(t).get("https://a.org/x")


def test_real_transport_never_follows_redirects_itself():
    import inspect

    from talent_atlas.http import RequestsTransport

    assert "allow_redirects=False" in inspect.getsource(RequestsTransport.send)


# ---------------------------------------------------------------- crawl-delay policy
def test_long_crawl_delay_is_honoured_in_full():
    t = FakeTransport()
    t.add("GET", "https://a.org/robots.txt", "User-agent: *\nCrawl-delay: 45\n")
    t.add("GET", "https://a.org/1", "ok")
    client, clock = make_client(t, min_interval_s=2.0)
    client.get("https://a.org/1")
    assert clock.sleeps == [pytest.approx(45.0)]  # the first version capped this at 30 s


def test_excessive_crawl_delay_means_not_crawling_rather_than_crawling_faster():
    t = FakeTransport()
    t.add("GET", "https://a.org/robots.txt", "User-agent: *\nCrawl-delay: 600\n")
    t.add("GET", "https://a.org/1", "ok")
    client, _ = make_client(t, min_interval_s=2.0)
    with pytest.raises(RobotsDisallowed, match="crawl delay of 600 s"):
        client.get("https://a.org/1")
    assert ("GET", "https://a.org/1", None) not in t.calls


def test_there_is_no_switch_to_ignore_robots():
    assert not hasattr(ClientConfig(), "respect_robots")
    with pytest.raises(TypeError):
        ClientConfig(respect_robots=False)  # type: ignore[call-arg]


def test_retry_after_http_date_is_honoured():
    import email.utils
    import time

    t = FakeTransport()
    url = "https://a.org/1"
    when = email.utils.formatdate(time.time() + 90, usegmt=True)
    t.add("GET", url, Response(503, url, {"retry-after": when}), "ok")
    client, clock = make_client(t, min_interval_s=0.0)
    assert client.get(url).text == "ok"
    assert clock.sleeps[-1] >= 80.0
