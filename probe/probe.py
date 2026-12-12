"""Reachability probe run on a GitHub-hosted runner. Saves ONLY probe/out/summary.json.

Review 2026-12-12: the first version also wrote the first 30 kB of every response into
probe/out/ and the workflow committed them. Those raw third-party payloads contained personal
data (a recruiter's name in a SmartRecruiters "creator" field, study-contact e-mail addresses
and phone numbers from ClinicalTrials.gov), so response bodies are no longer written at all:
status, size, content type and (for Workday) the reported total are enough to answer "does
this endpoint answer an honest client from a GitHub runner?". The SmartRecruiters API was
removed from the list because api.smartrecruiters.com/robots.txt says "Disallow: /".
"""
import json
import pathlib
import time

import requests

OUT = pathlib.Path("probe/out"); OUT.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "pharma-talent-atlas research probe (github.com/EmmaZhao422/pharma-talent-atlas)"}
WD = {"limit": 20, "offset": 0, "searchText": "", "appliedFacets": {}}
workday = {
 "lilly": ("lilly.wd5.myworkdayjobs.com","lilly","LLY"),
 "pfizer": ("pfizer.wd1.myworkdayjobs.com","pfizer","PfizerCareers"),
 "merck": ("msd.wd5.myworkdayjobs.com","msd","SearchJobs"),
 "sanofi": ("sanofi.wd3.myworkdayjobs.com","sanofi","SanofiCareers"),
 "astrazeneca": ("astrazeneca.wd3.myworkdayjobs.com","astrazeneca","Careers"),
 "novartis": ("novartis.wd3.myworkdayjobs.com","novartis","Novartis_Careers"),
 "roche": ("roche.wd3.myworkdayjobs.com","roche","roche-ext"),
 "gsk": ("gsk.wd5.myworkdayjobs.com","gsk","GSKCareers"),
 "amgen": ("amgen.wd1.myworkdayjobs.com","amgen","Careers"),
 "gilead": ("gilead.wd1.myworkdayjobs.com","gilead","gileadcareers"),
 "bms": ("bristolmyerssquibb.wd5.myworkdayjobs.com","bristolmyerssquibb","BMS"),
 "abbvie": ("abbvie.wd1.myworkdayjobs.com","abbvie","abbvie"),
 "takeda": ("takeda.wd3.myworkdayjobs.com","takeda","External"),
 "regeneron": ("regeneron.wd1.myworkdayjobs.com","regeneron","Careers"),
 "vertex": ("vrtx.wd501.myworkdayjobs.com","vrtx","Vertex_Careers"),
 "biogen": ("biibhr.wd3.myworkdayjobs.com","biibhr","external"),
 "jnj": ("jj.wd5.myworkdayjobs.com","jj","JJ"),
 "bayer": ("bayer.wd3.myworkdayjobs.com","bayer","External"),
 "novonordisk": ("novonordisk.wd3.myworkdayjobs.com","novonordisk","External"),
 "boehringer": ("boehringer.wd3.myworkdayjobs.com","boehringer","External"),
 "daiichi": ("daiichisankyo.wd1.myworkdayjobs.com","daiichisankyo","DSI"),
 "moderna": ("modernatx.wd1.myworkdayjobs.com","modernatx","M_tx"),
 "biontech": ("biontech.wd3.myworkdayjobs.com","biontech","BioNTech"),
 "teva": ("teva.wd3.myworkdayjobs.com","teva","External"),
 "astellas": ("astellas.wd5.myworkdayjobs.com","astellas","Astellas_Careers"),
}
gets = {
 "openfda_drugsfda": "https://api.fda.gov/drug/drugsfda.json?search=openfda.generic_name:%22semaglutide%22&limit=2",
 "openfda_faers_count": "https://api.fda.gov/drug/event.json?search=patient.drug.openfda.generic_name:%22semaglutide%22&count=patient.reaction.reactionmeddrapt.exact&limit=15",
 "openfda_enforcement": "https://api.fda.gov/drug/enforcement.json?search=openfda.generic_name:%22semaglutide%22&limit=2",
 "openfda_shortages": "https://api.fda.gov/drug/shortages.json?limit=2",
 "ctgov_v2": "https://clinicaltrials.gov/api/v2/studies?query.cond=obesity&query.intr=semaglutide&pageSize=2",
 "sec_submissions_lilly": "https://data.sec.gov/submissions/CIK0000059478.json",
 "sec_fts": "https://efts.sec.gov/LATEST/search-index?q=%22tirzepatide%22&forms=8-K&dateRange=custom&startdt=2026-10-01&enddt=2026-12-12",
 "fda_press_rss": "https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/press-releases/rss.xml",
 "fda_medwatch_rss": "https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/medwatch/rss.xml",
 "ema_news_rss": "https://www.ema.europa.eu/en/news.xml",
 "pubmed_esearch": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&term=tirzepatide&retmax=3&retmode=json&sort=date",
 "federal_register": "https://www.federalregister.gov/api/v1/documents.json?conditions[term]=semaglutide&per_page=2&order=newest",
 "gdelt_doc": "https://api.gdeltproject.org/api/v2/doc/doc?query=%22Wegovy%22&mode=artlist&maxrecords=5&format=json&timespan=7d",
 "google_news_rss": "https://news.google.com/rss/search?q=Wegovy+OR+Zepbound+when:7d&hl=en-US&gl=US&ceid=US:en",
 "globenewswire_novo": "https://www.globenewswire.com/RssFeed/organization/hNVHlKJOgBzVUOZ3bXlbrA==",
 "stooq_lly": "https://stooq.com/q/d/l/?s=lly.us&i=d",
 "stooq_nvo": "https://stooq.com/q/d/l/?s=nvo.us&i=d",
 "stooq_spx": "https://stooq.com/q/d/l/?s=^spx&i=d",
 "yahoo_chart_lly": "https://query1.finance.yahoo.com/v8/finance/chart/LLY?range=1mo&interval=1d",
 "rxnav": "https://rxnav.nlm.nih.gov/REST/rxcui.json?name=semaglutide",
 "greenhouse_vertex": "https://boards-api.greenhouse.io/v1/boards/vertexpharmaceuticals/jobs",
 "eightfold_bms": "https://careers.bms.com/api/apply/v2/jobs?domain=bms.com&start=0&num=2",
 "jnj_sitemap": "https://www.careers.jnj.com/sitemap.xml",
 "novonordisk_sitemap": "https://careers.novonordisk.com/sitemap.xml",
}
res = {}
for name,(host,tenant,site) in workday.items():
    url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    try:
        r = requests.post(url, json=WD, headers={**UA,"Accept":"application/json"}, timeout=30)
        body = r.text
        info = {"url": url, "status": r.status_code, "bytes": len(body)}
        try:
            j = r.json(); info["total"] = j.get("total"); info["facets"] = [f.get("facetParameter") for f in j.get("facets",[])]
            if j.get("jobPostings"):
                p = j["jobPostings"][0]["externalPath"]
                d = requests.get(f"https://{host}/wday/cxs/{tenant}/{site}{p}", headers={**UA,"Accept":"application/json"}, timeout=30)
                info["detail_status"] = d.status_code
        except Exception as e: info["parse_error"] = str(e)[:200]; info["looks_like_html"] = body.lstrip()[:15].lower().startswith(("<!doctype", "<html"))
    except Exception as e: info = {"url": url, "error": str(e)[:300]}
    res["workday_"+name] = info; time.sleep(1)
for name,url in gets.items():
    try:
        h = dict(UA)
        if "sec.gov" in url: h = {"User-Agent": "pharma-talent-atlas research probe (github.com/EmmaZhao422/pharma-talent-atlas)"}
        r = requests.get(url, headers=h, timeout=40)
        res[name] = {"url": url, "status": r.status_code, "bytes": len(r.text), "content_type": r.headers.get("content-type")}
    except Exception as e: res[name] = {"url": url, "error": str(e)[:300]}
    time.sleep(0.5)
res["_run_at_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
(OUT/"summary.json").write_text(json.dumps(res, indent=1))
print(json.dumps(res, indent=1))
