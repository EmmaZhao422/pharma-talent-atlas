#!/usr/bin/env python
"""Convert the researched ATS registry (registry/research/p2_ats_registry_*.yaml) into the
crawler's registry/companies.yaml.

The research file records what an honest, rate-limited client observed for each of the
top-50 companies on 2026-12-12. This script maps those observations onto adapter routes and
statuses. It is deterministic and makes no network requests. Adapter-specific URL patterns
that cannot be derived mechanically live in ``SITEMAP_ROUTES`` below.

    python scripts/import_research_registry.py registry/research/p2_ats_registry_2026-12-12.yaml
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml

SLUGS = {
    "novo": "novo-nordisk", "merckkgaa": "merck-kgaa", "sun": "sun-pharma", "jnj": "jnj",
    "sino": "sino-biopharm", "sph": "shanghai-pharma", "drreddys": "dr-reddys",
    "kyowakirin": "kyowa-kirin", "bausch": "bausch-health", "daiichi": "daiichi-sankyo",
    "boehringer": "boehringer-ingelheim",
}
RADANCY = {"url_pattern": r"/job/[^/]+/[^/]+/\d+/\d+/?$", "id_pattern": r"/(\d+)/?$"}
# Career-site (sitemap -> job page) routes, keyed by the research file's company key.
SITEMAP_ROUTES: dict[str, dict[str, Any]] = {
    "lilly": {"ats": "phenom", "sitemaps": ["https://careers.lilly.com/us/en/sitemap_index.xml"]},
    "merck": {"ats": "phenom", "sitemaps": ["robots:https://jobs.merck.com"]},
    "abbvie": {"ats": "jsonld", "sitemaps": ["https://careers.abbvie.com/sitemap.xml"],
               "url_pattern": "/en/job/", "id_pattern": r"-jid-(\d+)$"},
    "jnj": {"ats": "jsonld", "sitemaps": ["https://www.careers.jnj.com/sitemap.xml"],
            "url_pattern": r"/en/jobs/r-\d+", "id_pattern": r"/jobs/(r-\d+)/"},
    # listing_cap: the sitemap lists exactly 500 URLs; at or above the cap a crawl is recorded
    # as "partial" so that rotating out of the list is never read as a closure.
    "astrazeneca": {"ats": "jsonld", "sitemaps": ["https://careers.astrazeneca.com/sitemap.xml"], **RADANCY,
                    "listing_cap": 500},
    "roche": {"ats": "phenom", "sitemaps": ["https://careers.roche.com/global/en/sitemap_index.xml"]},
    "novartis": {"ats": "jsonld", "sitemaps": ["https://www.novartis.com/sitemap.xml"],
                 "url_pattern": "/careers/career-search/job/details/",
                 "id_pattern": r"/details/(req-\d+)"},
    "sanofi": {"ats": "jsonld", "sitemaps": ["https://jobs.sanofi.com/sitemap.xml"], **RADANCY},
    "gsk": {"ats": "phenom", "sitemaps": ["robots:https://jobs.gsk.com"]},
    "amgen": {"ats": "jsonld", "sitemaps": ["https://careers.amgen.com/sitemap.xml"], **RADANCY},
    "takeda": {"ats": "jsonld", "sitemaps": ["https://jobs.takeda.com/sitemap.xml"], **RADANCY},
    "bayer": {"ats": "jsonld", "sitemaps": ["https://jobs.bayer.com/sitemap.xml"],
              "url_pattern": r"/job/JR\d+", "id_pattern": r"/job/(JR\d+)"},
    "csl": {"ats": "jsonld", "sitemaps": ["https://jobs.csl.com/sitemap"],
            "url_pattern": r"/en/jobs/[^/]+-r-\d+/?$", "id_pattern": r"-(r-\d+)/?$"},
    "merckkgaa": {"ats": "phenom", "sitemaps": ["https://careers.emdgroup.com/us/en/sitemap_index.xml"]},
    "ucb": {"ats": "phenom", "sitemaps": ["https://careers.ucb.com/global/en/sitemap.xml"]},
    "organon": {"ats": "phenom", "sitemaps": ["robots:https://jobs.organon.com"]},
    "abbott": {"ats": "phenom", "sitemaps": ["https://www.jobs.abbott/us/en/sitemap_index.xml"]},
    "eisai": {"ats": "phenom", "sitemaps": ["https://careers.eisai.com/us/en/sitemap.xml"]},
    "jazz": {"ats": "jsonld", "sitemaps": ["https://careers.jazzpharma.com/sitemap.xml"], **RADANCY},
    "incyte": {"ats": "jsonld", "sitemaps": ["https://careers.incyte.com/sitemap.xml"],
               "url_pattern": r"/jobs/\d+", "id_pattern": r"/jobs/(\d+)"},
}
SUCCESSFACTORS_SITES = {
    "novo": "https://careers.novonordisk.com", "boehringer": "https://jobs.boehringer-ingelheim.com",
    "astellas": "https://careers.astellas.com", "daiichi": "https://careers.daiichisankyo.com",
    "bausch": "https://careers.bauschhealth.com", "grifols": "https://jobsearch.grifols.com",
    "servier": "https://jobs.servier.com", "sun": "https://careers.sunpharma.com",
    "stada": "https://jobs.stada.com", "perrigo": "https://careers.perrigo.com",
    "chiesi": "https://careers.chiesi.com",
}
# Vendor-API routes that should be tried before the career-site route.
API_FIRST = {"vertex", "teva", "bms", "kyowakirin"}
# Route statuses established by this project's own crawler (they override the probe).
OWN_OBSERVATIONS = {
    "vertex": (
        "gated",
        "own crawler 2026-12-12: list pages answer 200 (total=242) but the tenant returns "
        "HTTP 429 'Security Check' after ~10-12 requests (tried 2.5 s and 6 s spacing); a "
        "complete enumeration needs 13 pages. Partial snapshot kept; route not crawled.",
    ),
}
CHECKED = "2026-12-12"


def _vendor_routes(c: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in c.get("routes_vendor_api") or []:
        kind = r.get("type")
        observed = str(r.get("status_from_honest_ua_shell") or "")
        total = r.get("total_jobs")
        if kind == "workday_cxs":
            # A single probe request answering is not enough: our own full enumeration of
            # Vertex (13 pages needed) was throttled with HTTP 429 after ~10-12 requests,
            # at both 2.5 s and 6 s spacing. So "open on the probe" is only "untested" for
            # a complete crawl, and Vertex itself is recorded as gated.
            status = "untested" if observed == "open" else "gated"
            evidence = f"research probe: {observed}" + (f", total={total}" if total else "")
            if observed == "open":
                evidence += "; answered single probe requests, full enumeration not attempted"
            if observed.startswith("unstable"):
                evidence += " (answered on one of two tries; treated as gated)"
            if c["key"] in OWN_OBSERVATIONS:
                status, evidence = OWN_OBSERVATIONS[c["key"]]
            out.append({"ats": "workday",
                        "config": {"host": r["host"], "tenant": r["tenant"], "site": r["site"]},
                        "status": status, "checked_on": CHECKED, "evidence": evidence})
        elif kind == "smartrecruiters_posting_api":
            out.append({"ats": "smartrecruiters", "config": {"company_id": "AbbVie"},
                        "status": "disallowed", "checked_on": CHECKED,
                        "evidence": "API answers 200 (totalFound~2119) but "
                                    "api.smartrecruiters.com/robots.txt is 'User-agent: * / "
                                    "Disallow: /' (only LinkedInBot is allowed): not used"})
        elif kind == "eightfold_apply_v2_api":
            out.append({"ats": "eightfold",
                        "config": {"host": "www.careers.teva", "domain": "tevapharm.com"},
                        "status": "ok", "checked_on": CHECKED,
                        "evidence": f"robots.txt allows /api/apply; count={total}"})
        elif kind == "eightfold_pcsx_search_api":
            out.append({"ats": "eightfold",
                        "config": {"host": "jobs.bms.com", "domain": "bms.com", "api": "pcsx"},
                        "status": "ok", "checked_on": CHECKED,
                        "evidence": f"robots.txt allows /api/pcsx; search count={total}; "
                                    "position_details 200"})
        elif kind == "greenhouse_job_board_api":
            out.append({"ats": "greenhouse", "config": {"board_token": "kyowakirinusa90"},
                        "status": "ok", "checked_on": CHECKED,
                        "evidence": f"jobs?content=true -> 200, {total} jobs (North America only)"})
        elif kind == "icims_portal_html" and "disallow" in observed.lower():
            out.append({"ats": "icims", "config": {}, "status": "disallowed",
                        "checked_on": CHECKED, "evidence": observed[:200]})
    return out


def _site_routes(c: dict[str, Any]) -> list[dict[str, Any]]:
    key = c["key"]
    fallbacks = [r for r in c.get("routes_fallback_public_site") or [] if r.get("job_urls_seen")]
    if not fallbacks:
        return []
    fb = fallbacks[0]
    page_ok = "JobPosting" in str(fb.get("job_page_test") or "") and "HTTP 200" in str(
        fb.get("job_page_test") or ""
    )
    evidence = (f"research probe: sitemap(s) 200, {fb.get('job_urls_seen')} job URLs; "
                f"job page: {str(fb.get('job_page_test') or '')[:70]}")
    if key in SUCCESSFACTORS_SITES:
        cfg: dict[str, Any] = {"sitemaps": [SUCCESSFACTORS_SITES[key] + "/sitemap.xml"]}
        ats = "successfactors"
    elif key in SITEMAP_ROUTES:
        cfg = {k: v for k, v in SITEMAP_ROUTES[key].items() if k != "ats"}
        ats = SITEMAP_ROUTES[key]["ats"]
    else:
        return []
    return [{"ats": ats, "config": cfg, "status": "ok" if page_ok else "untested",
             "checked_on": CHECKED, "evidence": evidence}]


def convert(research: dict[str, Any]) -> dict[str, Any]:
    companies = []
    for c in research["companies"]:
        key = c["key"]
        vendor, site = _vendor_routes(c), _site_routes(c)
        routes = vendor + site if key in API_FIRST else site + vendor
        notes = [str(c["notes"])] if c.get("notes") else []
        if not any(r["status"] in ("ok", "untested") for r in routes):
            notes.append(f"no permitted route yet: {c.get('verified_how')}")
        companies.append(
            {
                "slug": SLUGS.get(key, key),
                "name": c["company"],
                "rank": c["rank"],
                "hq_country": c.get("hq_country"),
                "ticker": c.get("ticker"),
                "notes": " ".join(notes) or None,
                "routes": routes,
            }
        )
    return {"companies": companies}


HEADER = """\
# Pharma Talent Atlas - company registry.
#
# GENERATED by scripts/import_research_registry.py from
# registry/research/p2_ats_registry_2026-12-12.yaml (top-50 by FY2025 pharma revenue,
# Drug Discovery & Development "Pharma 50" 2026). After generation, statuses are updated
# from what our own crawler observed (see `evidence`). Edit by hand freely: this file is the
# source of truth for `atlas crawl`; re-running the importer overwrites manual edits.
#
# Route status: ok | untested | gated | disallowed | broken   (see src/talent_atlas/registry.py)
# A route marked `gated` is NOT crawled: the host answered with a bot challenge / 429 and we
# do not work around it.
"""


def main() -> int:
    src = Path(sys.argv[1] if len(sys.argv) > 1 else "registry/research/p2_ats_registry_2026-12-12.yaml")
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "registry/companies.yaml")
    data = convert(yaml.safe_load(src.read_text(encoding="utf-8")))
    body = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=110)
    out.write_text(HEADER + body, encoding="utf-8")
    print(f"wrote {out}: {len(data['companies'])} companies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
