"""Privacy tests: the ingest-time scrubber, every adapter against adversarial payloads, and
the audit that CI runs over committed and published data.

All payloads here are SYNTHETIC and adversarial on purpose: the names, addresses and numbers
are invented (RFC 2606 domains, 555 numbers, placeholder names) and exist only to prove that
person fields never reach a ``Posting`` and that contact details are scrubbed from text.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import subprocess
import sys
from pathlib import Path

import pytest

from talent_atlas import privacy_audit as pa
from talent_atlas.adapters import get_adapter_class
from talent_atlas.http import FakeTransport, Response, instant_client
from talent_atlas.models import Posting
from talent_atlas.registry import Company, Route
from talent_atlas.textutil import scrub_pii

REPO = Path(__file__).resolve().parents[1]
DAY = dt.date(2026, 12, 12)

# Invented people. Every one of these strings must be absent from whatever an adapter stores.
PEOPLE = ["Zelda Quixote", "Bartholomew Nonesuch", "Ottoline Farnsworth", "Ignatius Pemberton"]
EMAILS = ["zelda.quixote@example.com", "b.nonesuch@example.org", "ottoline (at) example (dot) com"]
PHONES = ["+45 30 79 55 55", "(617) 555-0123", "+49 (0) 6132 555-0100", "0203 555 0199", "1-800-555-0199"]
PROFILE = "https://www.linkedin.com/in/zelda-quixote-12345"
SECRETS = [*PEOPLE, *EMAILS, *PHONES, PROFILE, "E1234567"]

ADVERSARIAL_HTML = f"""
<h2>About the role</h2><p>You will run in vivo pharmacology studies and analyse flow cytometry data.</p>
<p>Recruiter: {PEOPLE[0]}</p>
<p>Hiring Manager - Dr. {PEOPLE[1]}</p>
<p>For further information, please contact {PEOPLE[2]} on {PHONES[0]} or {EMAILS[0]}.</p>
<p>Ansprechpartnerin: Frau {PEOPLE[3]}, Tel.: {PHONES[2]}</p>
<p>{PEOPLE[1]}<br>Tel. {PHONES[3]}<br>{EMAILS[1]}</p>
<p>Questions? Reach out to {PEOPLE[0]} ({EMAILS[2]}) or see {PROFILE}. Call {PHONES[1]} or {PHONES[4]}.</p>
<p>Salary range: $120,000 - $150,000 per year. Requisition 2026-10-1234, job R-123456. 5-7 years of experience.</p>
"""
KEPT = ["in vivo pharmacology", "$120,000 - $150,000", "2026-10-1234", "R-123456", "5-7 years"]


# --------------------------------------------------------------------------- scrubber
def test_scrubber_removes_every_adversarial_contact_detail_and_keeps_the_job_content():
    from talent_atlas.textutil import clean_description

    out = clean_description(ADVERSARIAL_HTML)
    for secret in SECRETS[:-1]:
        assert secret not in out, secret
    for kept in KEPT:
        assert kept in out, kept
    assert [k for k, _ in pa.scan_text(out)] == []


@pytest.mark.parametrize(
    "text",
    [
        "Tel: +44 (0)20 7946 0958",
        "Telefon 030 5550 1234",
        "call us at 1-855-555-5290 for an accommodation",
        "kontakte Mads Sorensen Holm på +45 3079 5555",
        "neem contact op met Anouk Verbruggen via a.verbruggen@example.com",
        "wenden Sie sich bitte an Herrn Thomas Beispiel (Tel. 089 5550-1109)",
        "Posted by: Max Mustermann",
        "Your Talent Acquisition Partner for this role is Erika Musterfrau.",
        "jane dot roe at example dot com",
    ],
)
def test_scrubber_international_forms(text):
    out = scrub_pii(text)
    assert [k for k, _ in pa.scan_text(out)] == [], out


@pytest.mark.parametrize(
    "text",
    [
        "Pay range 100,000 - 150,000 USD; 401(k); 24/7 operations; ISO 9001-2015",
        "Shift 6:00-14:30, 1,000-2,000 L bioreactors, 3-5 years, +10 years preferred",
        "Posted 2026-12-01. Job ID R-123456 / REQ-30528 / 1465652933",
        "Dr. Reddy's Laboratories and Contact Center Integration Lead",
        "May serve as the main point of contact\n\n- Maintain clinical acumen",
    ],
)
def test_scrubber_leaves_numbers_and_titles_alone(text):
    assert scrub_pii(text) == text


# --------------------------------------------------------------------------- adapters
def _dump(posting: Posting) -> str:
    return json.dumps(posting.model_dump(mode="json"), ensure_ascii=False)


def _assert_clean(postings: list[Posting]) -> None:
    assert postings, "adversarial payload produced no postings: the test would prove nothing"
    described = [p for p in postings if p.description]
    assert described, "no description reached the posting: the scrubber was not exercised"
    for p in postings:
        blob = _dump(p)
        for secret in SECRETS:
            assert secret not in blob, f"{secret!r} survived in {p.posting_key}"
        findings = [(k, w) for k, w, _ in pa.scan_json(p.model_dump(mode="json"))]
        assert findings == [], findings
    for kept in KEPT[:1]:
        assert any(kept in (p.description or "") for p in described)


def _adapter(ats: str, config: dict, transport: FakeTransport):
    return get_adapter_class(ats)(
        Company(slug="synthetic-co", name="Synthetic Co"), Route(ats=ats, config=config),
        instant_client(transport), DAY,
    )


def _person(i: int = 0) -> dict:
    first, last = PEOPLE[i].split()
    return {"name": PEOPLE[i], "firstName": first, "lastName": last, "email": EMAILS[0],
            "phone": PHONES[1], "employeeId": "E1234567", "avatarUrl": "https://img.example.com/e1234567.jpg"}


def _run(adapter) -> list[Posting]:
    result = adapter.list_postings()
    out = []
    for p in result.postings:
        out.append(p if adapter.list_has_description else adapter.fetch_detail(p))
    return out


def test_workday_adapter_drops_person_fields():
    t = FakeTransport()
    base = "https://synthetic.wd1.myworkdayjobs.com/wday/cxs/synthetic/Careers"
    path = "/job/Boston-MA/Scientist-In-Vivo_R-1"
    t.add("POST", f"{base}/jobs", {
        "total": 1,
        "jobPostings": [{"title": "Scientist, In Vivo", "externalPath": path, "locationsText": "Boston, MA",
                         "postedOn": "Posted Today", "bulletFields": ["R-1"],
                         "recruiter": _person(0), "hiringManager": _person(1)}],
    })
    t.add("GET", f"{base}{path}", {
        "jobPostingInfo": {"title": "Scientist, In Vivo", "jobDescription": ADVERSARIAL_HTML,
                           "location": "Boston, MA", "jobReqId": "R-1", "startDate": "2026-12-01",
                           "hiringManager": _person(1), "recruiters": [_person(0)],
                           "contactEmail": EMAILS[0], "contactPhone": PHONES[1]},
        "hiringOrganization": {"name": "Synthetic Co", "contact": _person(2)},
        "userAuthenticated": False, "creator": _person(3),
    })
    _assert_clean(_run(_adapter("workday", {"host": "synthetic.wd1.myworkdayjobs.com", "tenant": "synthetic",
                                            "site": "Careers"}, t)))


@pytest.mark.parametrize("api", ["apply_v2", "pcsx"])
def test_eightfold_adapter_drops_person_fields(api):
    t = FakeTransport()
    pos = {"id": 77, "name": "Scientist, In Vivo", "posting_name": "Scientist, In Vivo", "location": "Boston, MA",
           "locations": ["Boston, MA"], "t_create": 1796000000, "t_update": 1796000000, "department": "Research",
           "display_job_id": "R-1", "recruiter": _person(0), "hiring_manager": _person(1),
           "creator": PEOPLE[2], "recruiter_email": EMAILS[0], "hiringManagerName": PEOPLE[1]}
    detail = {**pos, "job_description": ADVERSARIAL_HTML, "positionExtraDetails": {"recruiter": _person(0)}}
    if api == "pcsx":
        host = "https://jobs.synthetic.example/api/pcsx"
        t.add("GET", f"{host}/search?domain=synthetic.example&query=&location=&start=0",
              {"data": {"positions": [pos], "count": 1}})
        t.add("GET", f"{host}/position_details?position_id=77&domain=synthetic.example&hl=en", {"data": detail})
    else:
        base = "https://jobs.synthetic.example/api/apply/v2/jobs"
        t.add("GET", f"{base}?domain=synthetic.example&start=0&num=10&sort_by=timestamp",
              {"positions": [pos], "count": 1})
        t.add("GET", f"{base}/77?domain=synthetic.example", detail)
    _assert_clean(_run(_adapter("eightfold", {"host": "jobs.synthetic.example", "domain": "synthetic.example",
                                              "api": api}, t)))


def test_greenhouse_adapter_drops_person_fields():
    t = FakeTransport()
    t.add("GET", "https://boards-api.greenhouse.io/v1/boards/synthetic/jobs?content=true", {
        "meta": {"total": 1},
        "jobs": [{"id": 5, "title": "Scientist, In Vivo", "content": ADVERSARIAL_HTML, "location": {"name": "Boston, MA"},
                  "first_published": "2026-12-01T00:00:00Z", "absolute_url": "https://boards.greenhouse.io/synthetic/jobs/5",
                  "departments": [{"name": "Research"}], "recruiter": _person(0), "hiring_team": {"hiring_managers": [_person(1)]},
                  "metadata": [{"name": "Recruiter", "value": PEOPLE[0]}, {"name": "Hiring Manager E-mail", "value": EMAILS[0]}]}],
    })
    _assert_clean(_run(_adapter("greenhouse", {"board_token": "synthetic"}, t)))


def test_lever_adapter_drops_person_fields():
    t = FakeTransport()
    t.add("GET", "https://api.lever.co/v0/postings/synthetic?mode=json", [{
        "id": "abc", "text": "Scientist, In Vivo", "description": ADVERSARIAL_HTML, "additional": f"Contact: {PEOPLE[0]}",
        "lists": [{"text": "Your recruiter", "content": f"<li>{PEOPLE[1]} - {EMAILS[1]}</li>"}],
        "categories": {"location": "Boston, MA", "team": "Research", "commitment": "Full-time"},
        "createdAt": 1796000000000, "hostedUrl": "https://jobs.lever.co/synthetic/abc",
        "owner": _person(0), "hiringManager": _person(1), "user": PEOPLE[2],
    }])
    _assert_clean(_run(_adapter("lever", {"site": "synthetic"}, t)))


def test_smartrecruiters_adapter_drops_creator_and_contacts():
    t = FakeTransport()
    base = "https://api.smartrecruiters.com/v1/companies/Synthetic/postings"
    stub = {"id": "9", "name": "Scientist, In Vivo", "refNumber": "R-1", "releasedDate": "2026-12-01T00:00:00Z",
            "location": {"city": "Boston", "region": "MA", "country": "us"}, "department": {"label": "Research"},
            "creator": _person(0), "recruiter": _person(1)}
    t.add("GET", f"{base}?limit=100&offset=0", {"totalFound": 1, "content": [stub]})
    t.add("GET", f"{base}/9", {
        **stub,
        "jobAd": {"sections": {"jobDescription": {"title": "Job", "text": ADVERSARIAL_HTML},
                               "additionalInformation": {"title": "More", "text": f"<p>Contact: {PEOPLE[3]}</p>"}}},
        "postingUrl": "https://jobs.smartrecruiters.com/Synthetic/9",
    })
    _assert_clean(_run(_adapter("smartrecruiters", {"company_id": "Synthetic"}, t)))


def _sitemap(url: str) -> str:
    return f'<?xml version="1.0"?><urlset><url><loc>{url}</loc><lastmod>2026-12-01</lastmod></url></urlset>'


def _jsonld_page() -> str:
    node = {
        "@context": "https://schema.org", "@type": "JobPosting", "title": "Scientist, In Vivo",
        "description": ADVERSARIAL_HTML, "datePosted": "2026-12-01", "identifier": {"value": "R-1"},
        "jobLocation": {"@type": "Place", "address": {"addressLocality": "Boston", "addressRegion": "MA", "addressCountry": "US"}},
        "hiringOrganization": {"name": "Synthetic Co", "telephone": PHONES[1], "email": EMAILS[0],
                               "contactPoint": {"@type": "ContactPoint", "name": PEOPLE[0], "telephone": PHONES[0]}},
        "author": {"@type": "Person", "name": PEOPLE[1]}, "employmentType": "FULL_TIME",
    }
    blob = {"recruiterName": PEOPLE[0], "hiringManager": PEOPLE[1], "sourcerName": PEOPLE[2], "employeeId": "E1234567"}
    return (f"<html><head><title>Scientist</title><script type=\"application/ld+json\">{json.dumps(node)}</script>"
            f"<script>window.pageData = {json.dumps(blob)};</script></head>"
            f"<body><div class='recruiter-card'>{PEOPLE[0]} {EMAILS[0]}</div></body></html>")


@pytest.mark.parametrize(
    ("ats", "url"),
    [
        ("jsonld", "https://careers.synthetic.example/job/scientist-in-vivo-1"),
        ("phenom", "https://careers.synthetic.example/us/en/job/R1/Scientist-In-Vivo"),
        ("icims", "https://careers-synthetic.icims.com/jobs/1/scientist/job"),
    ],
)
def test_jsonld_family_adapters_drop_person_fields(ats, url):
    t = FakeTransport()
    sm = "https://careers.synthetic.example/sitemap.xml"
    t.add("GET", sm, _sitemap(url))
    page = Response(200, url, {}, _jsonld_page().encode())
    t.add("GET", url, page)
    t.add("GET", url + "?in_iframe=1", page)
    _assert_clean(_run(_adapter(ats, {"sitemaps": [sm]}, t)))


def test_successfactors_adapter_drops_person_fields():
    url = "https://careers.synthetic.example/job/Boston-Scientist-In-Vivo/123456/"
    html = f"""<html><body><div itemscope itemtype="http://schema.org/JobPosting">
    <h1 itemprop="title">Scientist, In Vivo</h1>
    <span class="joblayouttoken-label">Location:</span><span>Boston, MA</span>
    <span class="joblayouttoken-label">Recruiter:</span><span>{PEOPLE[0]}</span>
    <span class="joblayouttoken-label">Hiring Manager:</span><span>{PEOPLE[1]}</span>
    <span class="joblayouttoken-label">Department:</span><span>Research</span>
    <span data-careersite-propertyid="customfield5">{PEOPLE[2]}</span>
    <div itemprop="description">{ADVERSARIAL_HTML}</div>
    <meta itemprop="datePosted" content="2026-12-01"></div></body></html>"""
    t = FakeTransport()
    sm = "https://careers.synthetic.example/sitemap.xml"
    t.add("GET", sm, _sitemap(url))
    t.add("GET", url, Response(200, url, {}, html.encode()))
    _assert_clean(_run(_adapter("successfactors", {"sitemaps": [sm]}, t)))


def test_every_adapter_has_an_adversarial_privacy_test():
    from talent_atlas.adapters import ADAPTERS

    source = Path(__file__).read_text(encoding="utf-8")
    for name in ADAPTERS:
        assert f'"{name}"' in source, f"no adversarial privacy test for adapter {name}"


def test_snapshot_rows_never_contain_description_text():
    p = Posting(company="c", ats="jsonld", source_id="1", title="T", apply_url="https://x.example/1",
                description=f"Recruiter: {PEOPLE[0]}", description_hash="h")
    assert "description" not in p.to_snapshot_row()
    assert PEOPLE[0] not in json.dumps(p.to_snapshot_row())


# --------------------------------------------------------------------------- the audit
def test_audit_detects_each_kind(tmp_path):
    bad = {
        "a.json": json.dumps({"content": [{"name": "Job", "creator": {"name": PEOPLE[0]}}]}),
        "b.jsonl.gz": gzip.compress((json.dumps({"title": "Scientist", "department": "mail zelda.quixote@synthetic-pharma.test"}) + "\n").encode()),
        "c.html": f"<p>please contact {PEOPLE[2]} on {PHONES[0]}</p><script>var s={{\"csrfToken\":\"cd25a0bc3fdd4ded88b286b02b85a9f6\"}}</script>",
        "d.csv": f"title,notes\nScientist,Recruiter: {PEOPLE[1]}\n",
        "e.txt": "key AIza" + "B" * 35 + " and eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop",
        "f.xml": f"<contact><hiringManagerName>x</hiringManagerName>Tel.: {PHONES[2]}</contact>",
    }
    for name, content in bad.items():
        (tmp_path / name).write_bytes(content if isinstance(content, bytes) else content.encode())
    findings = pa.audit_paths([tmp_path], base=tmp_path)
    by_file = {f.path: set() for f in findings}
    for f in findings:
        by_file[f.path].add(f.kind)
    assert by_file["a.json"] == {"person_field"}
    assert by_file["b.jsonl.gz"] == {"email"}
    assert {"contact_name", "phone", "secret:secret_assignment"} <= by_file["c.html"]
    assert by_file["d.csv"] == {"contact_name"}
    assert by_file["e.txt"] == {"secret:google_api_key", "secret:jwt"}
    assert "phone" in by_file["f.xml"]
    # the report never repeats a value in full
    report = "\n".join(str(f) for f in findings)
    for secret in SECRETS:
        assert secret not in report


def test_audit_parquet_and_no_false_positives_on_ordinary_rows(tmp_path):
    import pandas as pd

    ok = pd.DataFrame({
        "posting_key": ["c:jsonld:104120087200"],
        "title": ["Talent Acquisition Partner - Early Careers"],
        "department": ["Contact Center Operations"],
        "apply_url": ["https://x.example/job/Contact-Center-Integration/001/1377556155"],
        "req_id": ["2026-10-1234"],
        "posted_date": ["2026-12-01"],
    })
    ok.to_parquet(tmp_path / "ok.parquet")
    ok.to_csv(tmp_path / "ok.csv", index=False)
    (tmp_path / "ok.json").write_text(json.dumps({"rows": ok.to_numpy().tolist(), "columns": list(ok.columns)}))
    assert pa.audit_paths([tmp_path], base=tmp_path) == []
    bad = ok.assign(recruiter_name=[PEOPLE[0]], title=[f"Assistant to Mr. {PEOPLE[1].split()[1]}"])
    bad.to_parquet(tmp_path / "bad.parquet")
    kinds = {f.kind for f in pa.audit_paths([tmp_path / "bad.parquet"], base=tmp_path)}
    assert kinds == {"person_field", "contact_name"}


def test_redacted_person_fields_pass():
    doc = {"creator": {"name": "[REDACTED_PERSONAL_DATA]"}, "sourcerName": "REDACTED", "hiringManager": None,
           "recruiter": "", "email": "[email removed]"}
    assert list(pa.scan_json(doc)) == []


def test_committed_data_passes_the_audit():
    """The check CI runs: nothing committed under data/, registry/, tests/fixtures/, probe/out/,
    docs/ contains personal data or credentials."""
    proc = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "audit_personal_data.py")],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout[-3000:]
