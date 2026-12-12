"""Replay recorded real payloads (tests/fixtures) through the real adapters, offline.

Used by the adapter tests and by the offline demo. Each ``FixtureCase`` wires the recorded
responses to the URLs the adapter will request, so the full adapter code path
(pagination, parsing, detail enrichment) runs without network access.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from talent_atlas.adapters import get_adapter_class
from talent_atlas.http import FakeTransport, Response, instant_client
from talent_atlas.models import Posting
from talent_atlas.registry import Company, Route

DEFAULT_FIXTURES = Path("tests/fixtures")
FIXTURE_CRAWL_DATE = dt.date(2026, 12, 12)  # the day the fixtures were recorded


@dataclass
class FixtureCase:
    slug: str
    name: str
    ats: str
    config: dict[str, Any]
    wire: Callable[[FakeTransport, Path], None]
    detail_ids: list[str] = field(default_factory=list)  # postings that have a detail fixture
    notes: str = ""


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _wire_workday(t: FakeTransport, root: Path) -> None:
    base = "https://vrtx.wd501.myworkdayjobs.com/wday/cxs/vrtx/Vertex_Careers"
    page0 = _json(root / "workday/vertex_list_p0.json")
    page0 = {**page0, "total": len(page0["jobPostings"])}  # only one recorded page: shrink total
    t.add("POST", f"{base}/jobs", page0)
    t.add(
        "GET",
        f"{base}/job/United-States---Field-Based/Trade-Account-Associate-Director_REQ-30528",
        _json(root / "workday/vertex_detail.json"),
    )


def _wire_eightfold(t: FakeTransport, root: Path) -> None:
    base = "https://www.careers.teva/api/apply/v2/jobs"
    lst = _json(root / "eightfold/teva_list.json")
    lst = {**lst, "count": len(lst["positions"])}
    t.add("GET", f"{base}?domain=tevapharm.com&start=0&num=10&sort_by=timestamp", lst)
    t.add("GET", f"{base}/563602814104593?domain=tevapharm.com", _json(root / "eightfold/teva_detail.json"))


def _wire_pcsx(t: FakeTransport, root: Path) -> None:
    host = "https://jobs.bms.com/api/pcsx"
    lst = _json(root / "eightfold/bms_pcsx_search.json")
    lst["data"]["count"] = len(lst["data"]["positions"])
    t.add("GET", f"{host}/search?domain=bms.com&query=&location=&start=0", lst)
    t.add(
        "GET",
        f"{host}/position_details?position_id=137483323901&domain=bms.com&hl=en",
        _json(root / "eightfold/bms_pcsx_detail.json"),
    )


def _wire_greenhouse(t: FakeTransport, root: Path) -> None:
    data = _json(root / "greenhouse/kyowakirin_list.json")
    data = {**data, "meta": {"total": len(data["jobs"])}}
    t.add("GET", "https://boards-api.greenhouse.io/v1/boards/kyowakirinusa90/jobs?content=true", data)


def _wire_lever(t: FakeTransport, root: Path) -> None:
    t.add("GET", "https://api.lever.co/v0/postings/enveda?mode=json", _json(root / "lever/enveda_list.json"))


def _wire_smartrecruiters(t: FakeTransport, root: Path) -> None:
    base = "https://api.smartrecruiters.com/v1/companies/AbbVie/postings"
    lst = _json(root / "smartrecruiters/abbvie_list.json")
    lst = {**lst, "totalFound": len(lst["content"])}
    t.add("GET", f"{base}?limit=100&offset=0", lst)
    t.add("GET", f"{base}/3743990017412636", _json(root / "smartrecruiters/abbvie_detail.json"))


def _sitemap(urls: list[str]) -> str:
    body = "".join(f"<url><loc>{u}</loc><lastmod>2026-12-12</lastmod></url>" for u in urls)
    return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>'


def _wire_page(sitemap_url: str, job_url: str, fixture: str) -> Callable[[FakeTransport, Path], None]:
    def wire(t: FakeTransport, root: Path) -> None:
        # the sitemap is rebuilt around the one recorded job page (synthetic wrapper, real page)
        t.add("GET", sitemap_url, _sitemap([job_url]))
        t.add("GET", job_url, Response(200, job_url, {}, (root / fixture).read_bytes()))

    return wire


_ABBVIE_JOB = "https://careers.abbvie.com/en/job/senior-principal-research-scientist-engineering-in-north-chicago-il-jid-25723"
_JNJ_JOB = "https://www.careers.jnj.com/en/jobs/r-112060/executive-director-ai-native-biologics/"
_EMD_JOB = "https://careers.emdgroup.com/us/en/job/304806/Process-Engineer-II"
_NOVO_JOB = "https://careers.novonordisk.com/job/Bagsv%C3%A6rd-Advanced-Pilot-Scientist-Capi/1465652933/"

CASES: list[FixtureCase] = [
    FixtureCase("fixture-workday", "Workday CXS (Vertex payloads)", "workday",
                {"host": "vrtx.wd501.myworkdayjobs.com", "tenant": "vrtx", "site": "Vertex_Careers"},
                _wire_workday, ["REQ-30528"]),
    FixtureCase("fixture-eightfold", "Eightfold apply/v2 (Teva payloads)", "eightfold",
                {"host": "www.careers.teva", "domain": "tevapharm.com"}, _wire_eightfold,
                ["563602814104593"]),
    FixtureCase("fixture-eightfold-pcsx", "Eightfold pcsx (BMS payloads)", "eightfold",
                {"host": "jobs.bms.com", "domain": "bms.com", "api": "pcsx"}, _wire_pcsx,
                ["137483323901"]),
    FixtureCase("fixture-greenhouse", "Greenhouse (Kyowa Kirin NA payloads)", "greenhouse",
                {"board_token": "kyowakirinusa90"}, _wire_greenhouse),
    FixtureCase("fixture-lever", "Lever (Enveda payloads; not a top-50 company)", "lever",
                {"site": "enveda"}, _wire_lever),
    FixtureCase("fixture-smartrecruiters", "SmartRecruiters (AbbVie payloads, names redacted)",
                "smartrecruiters", {"company_id": "AbbVie"}, _wire_smartrecruiters,
                ["3743990017412636"]),
    FixtureCase("fixture-jsonld", "Sitemap + JSON-LD (AbbVie job page)", "jsonld",
                {"sitemaps": ["https://careers.abbvie.com/sitemap.xml"], "url_pattern": "/en/job/",
                 "id_pattern": r"-jid-(\d+)$"},
                _wire_page("https://careers.abbvie.com/sitemap.xml", _ABBVIE_JOB, "jsonld/abbvie_job.html"),
                ["25723"]),
    FixtureCase("fixture-jsonld-jnj", "Sitemap + JSON-LD (J&J job page, trimmed)", "jsonld",
                {"sitemaps": ["https://www.careers.jnj.com/sitemap.xml"],
                 "url_pattern": r"/en/jobs/r-\d+", "id_pattern": r"/jobs/(r-\d+)/"},
                _wire_page("https://www.careers.jnj.com/sitemap.xml", _JNJ_JOB, "jsonld/jnj_job_trimmed.html"),
                ["r-112060"]),
    FixtureCase("fixture-phenom", "Phenom (EMD job page)", "phenom",
                {"sitemaps": ["https://careers.emdgroup.com/us/en/sitemap1.xml"]},
                _wire_page("https://careers.emdgroup.com/us/en/sitemap1.xml", _EMD_JOB, "phenom/emd_job.html"),
                ["304806"]),
    FixtureCase("fixture-successfactors", "SuccessFactors RMK (Novo Nordisk job page)",
                "successfactors", {"sitemaps": ["https://careers.novonordisk.com/sitemap.xml"]},
                _wire_page("https://careers.novonordisk.com/sitemap.xml", _NOVO_JOB,
                           "successfactors/novonordisk_job.html"),
                ["1465652933"]),
]


def replay_case(
    case: FixtureCase, fixtures_dir: Path = DEFAULT_FIXTURES, crawl_date: dt.date = FIXTURE_CRAWL_DATE
) -> tuple[list[Posting], int | None, FakeTransport]:
    """Run one adapter end-to-end against its recorded payloads.

    Returns ``(postings, reported_total, transport)``; postings with a detail fixture are
    enriched through ``fetch_detail``.
    """
    transport = FakeTransport()
    case.wire(transport, Path(fixtures_dir))
    company = Company(slug=case.slug, name=case.name)
    route = Route(ats=case.ats, config=case.config)
    adapter = get_adapter_class(case.ats)(company, route, instant_client(transport), crawl_date)
    result = adapter.list_postings()
    postings = []
    for p in result.postings:
        p = p.model_copy(update={"list_hash": p.compute_list_hash()})
        if p.source_id in case.detail_ids:
            p = adapter.fetch_detail(p)
        postings.append(p)
    return postings, result.reported_total, transport


def replay_all(fixtures_dir: Path = DEFAULT_FIXTURES) -> dict[str, list[Posting]]:
    """All fixture cases whose files are present (missing fixture files are skipped)."""
    out: dict[str, list[Posting]] = {}
    for case in CASES:
        try:
            out[case.slug] = replay_case(case, fixtures_dir)[0]
        except FileNotFoundError:
            continue
    return out
