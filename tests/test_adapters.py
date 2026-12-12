"""Adapter tests on REAL recorded payloads (tests/fixtures), replayed offline through the
full adapter code path. The only synthetic piece is the Workday pagination/slicing tenant
in ``synthetic_workday_tenant`` (no real tenant payload is large enough to record)."""

from __future__ import annotations

import datetime as dt
import json
import re

import pytest

from talent_atlas.adapters import ADAPTERS, AdapterConfigError, get_adapter_class
from talent_atlas.adapters.jsonld import title_from_slug
from talent_atlas.adapters.sitemap import parse_sitemap
from talent_atlas.adapters.structured import extract_job_fields, parse_date
from talent_atlas.adapters.workday import (
    RESULT_CAP,
    choose_slicing_facet,
    flatten_facets,
    parse_posted_on,
    source_id_from_path,
)
from talent_atlas.http import Blocked, FakeTransport, Response, instant_client
from talent_atlas.models import DatePrecision
from talent_atlas.registry import Company, Route
from talent_atlas.replay import CASES, replay_case

CASE = {c.slug: c for c in CASES}


def _by_id(postings):
    return {p.source_id: p for p in postings}


def test_every_adapter_has_a_fixture_case():
    covered = {c.ats for c in CASES}
    assert covered >= set(ADAPTERS) - {"icims"}, "icims is the only adapter without real fixtures"


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.slug)
def test_replay_produces_valid_postings(case, fixtures_dir):
    postings, total, transport = replay_case(case, fixtures_dir)
    assert postings and total == len(postings)
    for p in postings:
        assert p.company == case.slug and p.ats == case.ats
        assert p.title.strip() and p.apply_url.startswith("https://")
        assert p.posting_key == f"{case.slug}:{case.ats}:{p.source_id}"
        assert len(p.content_hash) == 32 and p.list_hash
    for sid in case.detail_ids:
        d = _by_id(postings)[sid]
        assert d.description and d.description_hash and d.detail_date == dt.date(2026, 12, 12)
        assert not re.search(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", d.description)  # e-mails are scrubbed
    # the client asked robots.txt before anything else on each host
    assert transport.calls[0][1].endswith("/robots.txt")


def test_workday_vertex_list_and_detail(fixtures_dir):
    postings, total, _ = replay_case(CASE["fixture-workday"], fixtures_dir)
    assert total == 20 and len(postings) == 20
    p = _by_id(postings)["REQ-30528"]
    assert p.title == "Trade Account Associate Director"
    assert p.req_id == "REQ-30528"
    assert p.posted_date == dt.date(2026, 11, 6) and p.posted_date_precision is DatePrecision.EXACT
    assert p.employment_type == "full_time"
    assert p.locations[0].country == "US"
    assert p.apply_url.endswith("/Vertex_Careers/job/United-States---Field-Based/Trade-Account-Associate-Director_REQ-30528")
    assert "Vertex" in p.description
    stub = _by_id(postings)["REQ-30812"]  # list-only posting: this tenant sends no postedOn
    assert stub.description is None and stub.posted_date is None
    assert stub.locations[0].city == "Boston" and stub.locations[0].region == "MA"


def test_workday_detail_truncated_research_fixture_parses(fixtures_dir, crawl_date):
    data = json.loads((fixtures_dir / "workday/vertex_detail_dmpk_truncated.json").read_text())
    company = Company(slug="vertex", name="Vertex")
    route = Route(ats="workday", config={"host": "h", "tenant": "t", "site": "s"})
    adapter = get_adapter_class("workday")(company, route, instant_client(FakeTransport()), crawl_date)
    stub = adapter.make_posting(raw={}, source_id="REQ-30600", title="x", apply_url="https://h/en-US/s/job/Boston-MA/x_REQ-30600")
    out = adapter.parse_detail(stub, data)
    assert out.title == "DMPK Research Scientist" and out.req_id == "REQ-30600"
    assert out.posted_date_precision is DatePrecision.EXACT


def test_workday_posted_on_parsing(crawl_date):
    assert parse_posted_on("Posted Today", crawl_date) == (crawl_date, DatePrecision.RELATIVE)
    assert parse_posted_on("Posted Yesterday", crawl_date)[0] == dt.date(2026, 12, 11)
    assert parse_posted_on("Posted 3 Days Ago", crawl_date) == (dt.date(2026, 12, 9), DatePrecision.RELATIVE)
    assert parse_posted_on("Posted 30+ Days Ago", crawl_date) == (dt.date(2026, 11, 12), DatePrecision.AT_OR_BEFORE)
    assert parse_posted_on(None, crawl_date) == (None, DatePrecision.UNKNOWN)


def test_workday_source_id_is_independent_of_title_slug():
    assert source_id_from_path("/job/Boston-MA/Some-Title_REQ-30812") == "REQ-30812"
    assert source_id_from_path("/job/Boston-MA/Renamed-Title_REQ-30812") == "REQ-30812"
    assert source_id_from_path("/job/UK/Summer-Intern_REQ-30369-1") == "REQ-30369-1"


def test_workday_facets_from_real_payload(fixtures_dir):
    data = json.loads((fixtures_dir / "workday/vertex_list_p0.json").read_text())
    facets = flatten_facets(data["facets"])
    assert "jobFamilyGroup" in facets and "locations" in facets  # nested locationMainGroup is flattened
    assert all("id" in v for values in facets.values() for v in values)
    # 25 of Vertex's 242 jobs carry no job family, so slicing on it would silently lose them:
    # the chooser must skip it and pick a facet that covers every posting.
    assert sum(v["count"] for v in facets["jobFamilyGroup"]) == 217 < data["total"] == 242
    assert choose_slicing_facet(facets, data["total"], set()) == "locationCountry"


def synthetic_workday_tenant(n_jobs: int):
    """SYNTHETIC Workday tenant (not real data) that enforces the real API limits:
    20 results per page, nothing beyond offset 2,000, facets with counts."""
    families = ["fam-research", "fam-manufacturing", "fam-commercial"]
    countries = ["ctry-us", "ctry-de"]
    jobs = [
        {"id": i, "fam": families[0] if i % 10 < 6 else families[1 + i % 2], "ctry": countries[i % 2]}
        for i in range(n_jobs)
    ]

    def handler(method, url, body):
        if method != "POST" or not url.endswith("/jobs"):
            return None
        applied = body["appliedFacets"]
        sel = [j for j in jobs
               if j["fam"] in applied.get("jobFamilyGroup", [j["fam"]])
               and j["ctry"] in applied.get("locationCountry", [j["ctry"]])]
        offset = body["offset"]
        assert body["limit"] == 20
        page = sel[offset : offset + 20] if offset < RESULT_CAP else []
        facets = [
            {"facetParameter": "jobFamilyGroup", "values": [
                {"id": f, "descriptor": f, "count": sum(j["fam"] == f for j in sel)} for f in families]},
            {"facetParameter": "locationMainGroup", "values": [
                {"facetParameter": "locationCountry", "values": [
                    {"id": c, "descriptor": c, "count": sum(j["ctry"] == c for j in sel)} for c in countries]}]},
        ]
        payload = {
            "total": len(sel) if offset == 0 else 0,  # real quirk: total only on the first page
            "jobPostings": [
                {"title": f"Synthetic job {j['id']}", "externalPath": f"/job/X/Synthetic-job_R{j['id']:05d}",
                 "locationsText": "Boston, MA", "postedOn": "Posted Today", "bulletFields": [f"R{j['id']:05d}"]}
                for j in page],
            "facets": facets,
        }
        return Response(200, url, {}, json.dumps(payload).encode())

    return handler


def _workday(transport, crawl_date, budget=5000):
    company = Company(slug="synthetic", name="Synthetic tenant")
    route = Route(ats="workday", config={"host": "syn.wd1.myworkdayjobs.com", "tenant": "syn", "site": "Ext"})
    return get_adapter_class("workday")(company, route, instant_client(transport, request_budget=budget), crawl_date)


def test_workday_paginates_small_tenant(crawl_date):
    t = FakeTransport()
    t.add_handler(synthetic_workday_tenant(45))
    result = _workday(t, crawl_date).list_postings()
    assert result.reported_total == 45 and len(result.postings) == 45
    assert sum(1 for c in t.calls if c[0] == "POST") == 3  # 20 + 20 + 5
    assert not result.notes


def test_workday_slices_on_facets_beyond_the_2000_cap(crawl_date):
    # 4,500 jobs: research = 2,700 (> cap, needs a second facet), others 900 each
    t = FakeTransport()
    t.add_handler(synthetic_workday_tenant(4500))
    result = _workday(t, crawl_date).list_postings()
    assert result.reported_total == 4500
    assert len({p.source_id for p in result.postings}) == 4500  # complete and de-duplicated
    assert any("sliced on facet 'jobFamilyGroup'" in n for n in result.notes)
    assert any("sliced on facet 'locationCountry'" in n for n in result.notes)
    offsets = [c[2]["offset"] for c in t.calls if c[0] == "POST"]
    assert max(offsets) < RESULT_CAP


def test_workday_budget_exhaustion_yields_partial_list(crawl_date):
    t = FakeTransport()
    t.add_handler(synthetic_workday_tenant(400))
    result = _workday(t, crawl_date, budget=6).list_postings()  # robots + 5 pages
    assert 0 < len(result.postings) < 400
    assert any("budget exhausted" in n for n in result.notes)


def test_workday_challenge_page_raises_blocked(fixtures_dir, crawl_date):
    page = (fixtures_dir / "workday/challenge_429_page.html").read_bytes()
    t = FakeTransport()
    url = "https://syn.wd1.myworkdayjobs.com/wday/cxs/syn/Ext/jobs"
    t.add("POST", url, Response(429, url, {"content-type": "text/html"}, page))
    with pytest.raises(Blocked):
        _workday(t, crawl_date).list_postings()


def test_eightfold_teva(fixtures_dir):
    postings, total, _ = replay_case(CASE["fixture-eightfold"], fixtures_dir)
    p = _by_id(postings)["563602814104593"]
    assert total == 3
    assert p.title == "Manager, Data Management"  # posting_name, not the internal job-code name
    assert p.req_id == "71874" and p.department == "Project Management"
    assert p.locations[0].city == "West Chester" and p.locations[0].country == "US"
    assert p.posted_date_precision is DatePrecision.EXACT and p.remote == "onsite"
    assert p.list_token and len(p.description) > 1000
    assert p.apply_url == "https://www.careers.teva/careers/job/563602814104593"


def test_eightfold_pcsx_bms(fixtures_dir):
    postings, _, transport = replay_case(CASE["fixture-eightfold-pcsx"], fixtures_dir)
    p = _by_id(postings)["137483323901"]
    assert p.title == "Sr. Scientist, Radiopharmaceuticals" and p.req_id == "R1605914"
    assert (p.locations[0].city, p.locations[0].region, p.locations[0].country) == ("Indianapolis", "IN", "US")
    assert p.department is None  # "Not Applicable" is normalised away
    assert "RayzeBio" in p.description
    assert any("/api/pcsx/search" in c[1] for c in transport.calls)


def test_greenhouse_kyowa_kirin(fixtures_dir):
    postings, total, transport = replay_case(CASE["fixture-greenhouse"], fixtures_dir)
    assert total == 3 and len(transport.calls) == 2  # robots + one list call, no detail calls
    p = _by_id(postings)["7660688003"]
    assert p.title == "Associate Director, Veeva Vault Architect" and p.req_id == "1361"
    assert p.department == "Information Technology"
    assert p.posted_date == dt.date(2026, 3, 11)
    assert p.locations[0].region == "NJ"
    assert p.description.startswith("Kyowa Kirin is a fast-growing") and "<p>" not in p.description


def test_lever_enveda(fixtures_dir):
    postings, _, _ = replay_case(CASE["fixture-lever"], fixtures_dir)
    p = _by_id(postings)["8f897021-ff62-45ea-b7bd-1eaabb099088"]
    assert p.title == "Assoc. Director, Medicinal Chemistry"
    assert p.employment_type == "full_time" and p.remote == "onsite" and p.department == "Pipeline"
    assert "WHAT WE'RE LOOKING FOR" in p.description  # list sections are included


def test_smartrecruiters_abbvie_drops_personal_data(fixtures_dir):
    postings, total, _ = replay_case(CASE["fixture-smartrecruiters"], fixtures_dir)
    assert total == 2
    p = _by_id(postings)["3743990017412636"]
    assert p.req_id == "R00155402" and p.employment_type == "full_time"
    assert p.locations[0].site_label == "North Chicago, IL, US"
    assert p.posted_date == dt.date(2026, 12, 12)
    dumped = p.model_dump_json()
    assert "creator" not in dumped and "Hiring Manager" not in dumped
    remote = _by_id(postings)["3743990017411766"]
    assert remote.remote == "remote" and remote.description is None


def test_jsonld_abbvie_job_page(fixtures_dir):
    postings, _, _ = replay_case(CASE["fixture-jsonld"], fixtures_dir)
    (p,) = postings
    assert p.source_id == "25723"
    assert p.title == "Senior Principal Research Scientist Engineering"
    assert p.department == "Research & Development" and p.employment_type == "full_time"
    assert (p.locations[0].city, p.locations[0].region) == ("North Chicago", "IL")
    assert p.posted_date == dt.date(2026, 5, 6)
    assert "Structured pay range: $160,500 - $305,000." in p.description


def test_jsonld_jnj_entity_encoded_script_type(fixtures_dir):
    postings, _, _ = replay_case(CASE["fixture-jsonld-jnj"], fixtures_dir)
    (p,) = postings
    assert p.source_id == "r-112060" and p.req_id == "R-112060"
    assert p.title == "Executive Director AI-Native Biologics"
    assert [loc.region for loc in p.locations] == ["PA", "MA"]


def test_phenom_emd_job_page(fixtures_dir):
    postings, _, _ = replay_case(CASE["fixture-phenom"], fixtures_dir)
    (p,) = postings
    assert p.source_id == "304806" and p.title == "Process Engineer II"
    assert p.posted_date == dt.date(2026, 10, 30) and p.employment_type == "full_time"
    assert p.locations[0].site_label == "Jaffrey, NH, US"
    assert p.description.startswith("Work Your Magic with us!")


def test_successfactors_novo_microdata(fixtures_dir):
    postings, _, _ = replay_case(CASE["fixture-successfactors"], fixtures_dir)
    (p,) = postings
    assert p.source_id == "1465652933" and p.title == "Advanced Pilot Scientist"
    assert p.locations[0].country == "DK" and p.department == "Engineering & Technical"
    assert "570.200 DKK to 838.100 DKK" in p.description
    assert p.list_token is None  # RMK lastmod is a site-wide build date: not used as a change token


def test_real_sitemaps_parse(fixtures_dir):
    novo, children = parse_sitemap((fixtures_dir / "successfactors/novonordisk_sitemap.xml").read_text())
    assert len(novo) == 482 and not children  # non-standard google.com namespace
    assert novo[0].lastmod == dt.date(2026, 12, 5)
    assert all("careers.novonordisk.com/job/" in e.url for e in novo)
    _, index_children = parse_sitemap((fixtures_dir / "phenom/emd_sitemap_index.xml").read_text())
    assert index_children == [
        "https://careers.emdgroup.com/us/en/sitemap1.xml",
        "https://careers.emdgroup.com/us/en/sitemap2.xml",
    ]
    # Workday's own sitemap lists only 100 of the tenant's 242 postings (and the HTML job
    # pages answer with a bot challenge), so it is not a usable enumeration route.
    vertex, _ = parse_sitemap((fixtures_dir / "workday/vertex_sitemap.xml").read_text())
    assert len(vertex) == 100


def test_sitemap_index_is_followed_and_failures_make_the_crawl_note_it(fixtures_dir, crawl_date):
    t = FakeTransport()
    t.add("GET", "https://careers.emdgroup.com/us/en/sitemap_index.xml",
          (fixtures_dir / "phenom/emd_sitemap_index.xml").read_bytes())
    t.add("GET", "https://careers.emdgroup.com/us/en/sitemap1.xml",
          (fixtures_dir / "phenom/emd_sitemap1_first40.xml").read_bytes())
    # sitemap2.xml is not wired -> 404
    company = Company(slug="emd", name="EMD")
    route = Route(ats="phenom", config={"sitemaps": ["https://careers.emdgroup.com/us/en/sitemap_index.xml"]})
    adapter = get_adapter_class("phenom")(company, route, instant_client(t), crawl_date)
    result = adapter.list_postings()
    assert len(result.postings) == 30 and all(p.source_id.isdigit() for p in result.postings)
    assert any(n.startswith("incomplete sitemap") and "sitemap2.xml" in n for n in result.notes)


def test_robots_listed_sitemaps_are_used(fixtures_dir, crawl_date):
    t = FakeTransport()
    t.add("GET", "https://careers.emdgroup.com/robots.txt", (fixtures_dir / "robots/emd_robots.txt").read_bytes())
    for locale in ("ca/fr", "us/en"):
        t.add("GET", f"https://careers.emdgroup.com/{locale}/sitemap_index.xml",
              "<urlset><url><loc>https://careers.emdgroup.com/us/en/job/1/A</loc></url></urlset>")
    company = Company(slug="emd", name="EMD")
    route = Route(ats="phenom", config={"sitemaps": ["robots:https://careers.emdgroup.com"]})
    result = get_adapter_class("phenom")(company, route, instant_client(t), crawl_date).list_postings()
    assert [p.source_id for p in result.postings] == ["1"]  # same job in two locales: one posting


def test_structured_helpers():
    assert parse_date("2026-05-06T14:02:40+00:00") == dt.date(2026, 5, 6)
    assert parse_date("Fri Dec 05 00:00:00 UTC 2026") == dt.date(2026, 12, 5)
    assert parse_date("not a date") is None
    assert extract_job_fields("<html><body>no structured data</body></html>") is None
    graph = ('<script type="application/ld+json">{"@graph":[{"@type":"WebPage"},{"@type":["JobPosting"],'
             '"title":"R&amp;D Lead","description":"<p>x</p>","jobLocationType":"TELECOMMUTE",'
             '"baseSalary":{"currency":"USD","value":{"minValue":90000,"maxValue":120000,"unitText":"YEAR"}}}]}</script>')
    fields = extract_job_fields(graph)
    assert fields["title"] == "R&D Lead" and fields["remote"] == "remote"
    assert "USD 90000 - 120000 per year" in fields["description_html"]
    assert title_from_slug("https://x.org/en/job/senior-scientist-in-boston-jid-12") == "senior scientist in boston jid 12"


def test_missing_config_is_reported_clearly(crawl_date):
    with pytest.raises(AdapterConfigError, match="requires config keys"):
        get_adapter_class("workday")(Company(slug="x", name="X"), Route(ats="workday", config={"host": "h"}),
                                     instant_client(FakeTransport()), crawl_date)
    with pytest.raises(AdapterConfigError, match="no adapter named"):
        get_adapter_class("taleo")


def test_successfactors_label_fields_fallback(fixtures_dir, crawl_date):
    """Sun Pharma's RMK theme has no .jobGeoLocation: location and date come from labels."""
    company = Company(slug="sun", name="Sun Pharma")
    route = Route(ats="successfactors", config={"sitemaps": ["https://careers.sunpharma.com/sitemap.xml"]})
    adapter = get_adapter_class("successfactors")(company, route, instant_client(FakeTransport()), crawl_date)
    url = "https://careers.sunpharma.com/job/Senior-Manager-HRBP/61717944/"
    stub = adapter.make_posting(raw={}, source_id=adapter.source_id_for(url), title="x", apply_url=url)
    out = adapter.parse_detail(stub, (fixtures_dir / "successfactors/sunpharma_job.html").read_text())
    assert out.source_id == "61717944" and out.title == "Senior Manager - HRBP"
    assert out.locations[0].city == "Pithampur" and out.locations[0].country == "IN"
    assert out.posted_date == dt.date(2026, 11, 21) and out.posted_date_precision is DatePrecision.EXACT


# ================================================================== review round 1 additions
def test_same_id_under_several_locales_keeps_the_english_page():
    """jobs.merck.com / jobs.organon.com list one id under /us/en/, /ca/fr/, /br/pt/ ...; the
    first version kept whichever came first, and the non-English pages have no JobPosting
    markup (29 'no schema.org JobPosting' errors for Merck on 2026-12-12, all /ca/fr/)."""
    from talent_atlas.adapters.jsonld import locale_rank

    t = FakeTransport()
    sm = "https://jobs.synthetic.example/sitemap.xml"
    urls = [
        "https://jobs.synthetic.example/ca/fr/job/R1/Scientifique-principal",
        "https://jobs.synthetic.example/us/en/job/R1/Principal-Scientist",
        "https://jobs.synthetic.example/br/pt/job/R2/Cientista",
        "https://jobs.synthetic.example/us/en/job/R3/Engineer",
        "https://jobs.synthetic.example/de/de/job/R3/Ingenieur",
    ]
    body = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
    t.add("GET", sm, f"<urlset>{body}</urlset>")
    adapter = get_adapter_class("phenom")(
        Company(slug="synthetic", name="Synthetic"), Route(ats="phenom", config={"sitemaps": [sm]}),
        instant_client(t), dt.date(2026, 12, 12),
    )
    result = adapter.list_postings()
    by_id = {p.source_id: p.apply_url for p in result.postings}
    assert by_id == {"R1": urls[1], "R2": urls[2], "R3": urls[3]}
    assert result.reported_total == 3
    assert any("locale / location copies" in n for n in result.notes)
    assert locale_rank(urls[1]) < locale_rank(urls[0])
    assert locale_rank("https://careers.novonordisk.com/job/Bagsvaerd-Scientist/1/") == 1


def test_non_sitemap_document_is_reported_not_parsed_as_empty():
    from talent_atlas.adapters.sitemap import fetch_sitemap_entries

    t = FakeTransport()
    t.add("GET", "https://a.org/sitemap.xml", "<html><body>Scheduled maintenance</body></html>")
    entries, failures = fetch_sitemap_entries(instant_client(t), ["https://a.org/sitemap.xml"])
    assert entries == [] and failures == ["https://a.org/sitemap.xml (not a sitemap document)"]
