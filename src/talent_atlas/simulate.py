"""Offline demo: a SIMULATED multi-day timeline (``atlas run-all --offline``).

Nothing in here is real hiring data. Two kinds of company appear in the demo:

* ``fixture-*``: a handful of REAL postings parsed from the recorded payloads in
  ``tests/fixtures`` by the real adapters. Their *timeline* (which days they are present)
  is simulated.
* ``demo-*``: fully SYNTHETIC companies with template-generated titles and descriptions,
  built so that every analysis has something to show: different duration distributions per
  function, reposts, edits, multi-location duplicates, a failed day, a partial day, a gated
  day, and a planted modality shift.

Every crawl-health record written here has ``simulated: true`` and ``runner:
"offline-demo"``; the dashboard shows a banner whenever such records are present.
"""

from __future__ import annotations

import datetime as dt
import logging
import random
import shutil
from dataclasses import dataclass
from pathlib import Path

from talent_atlas.geo import parse_locations
from talent_atlas.models import CrawlHealth, CrawlStatus, DatePrecision, Posting
from talent_atlas.replay import DEFAULT_FIXTURES, replay_all
from talent_atlas.storage.snapshots import SnapshotStore
from talent_atlas.textutil import sha256_hex

log = logging.getLogger(__name__)
DEMO_START = dt.date(2026, 11, 2)
MARKER = "SIMULATED_DEMO_DATA"

_FUNCTIONS: dict[str, dict[str, object]] = {
    "research": {
        "titles": ["Scientist, {area} Discovery", "Senior Scientist, {mod}", "Principal Scientist, {area} Biology",
                   "Research Associate, {mod}", "Postdoctoral Fellow, {area}"],
        "tasks": ["Design and run cell culture and flow cytometry experiments to characterise candidates.",
                  "Develop ELISA and qPCR assays and analyse NGS data with Python.",
                  "Lead in vivo pharmacology studies and interpret PK/PD data.",
                  "Apply protein engineering and structural biology (cryo-EM) to optimise molecules."],
        "mean_days": 45, "degree": "PhD in biology, chemistry or a related field",
    },
    "clinical_development": {
        "titles": ["Clinical Trial Manager, {area}", "Clinical Scientist, {area}", "Senior Clinical Research Associate",
                   "Associate Director, Clinical Operations"],
        "tasks": ["Oversee clinical trials in line with GCP and ICH guidelines and manage CROs.",
                  "Contribute to protocol design and clinical development plans for Phase 2 studies.",
                  "Review clinical data management deliverables and support regulatory submissions."],
        "mean_days": 35, "degree": "Bachelor's degree in life sciences; advanced degree preferred",
    },
    "cmc_manufacturing": {
        "titles": ["Process Engineer, {mod} Manufacturing", "Manufacturing Technician II", "Senior Process Development Scientist",
                   "Bioprocess Associate", "Supply Chain Planner"],
        "tasks": ["Operate bioreactors and downstream processing equipment under cGMP.",
                  "Support tech transfer, scale-up and process validation (PPQ).",
                  "Author batch records and investigate deviations with quality assurance."],
        "mean_days": 25, "degree": "Bachelor's degree in engineering or high school diploma with experience",
    },
    "quality": {
        "titles": ["QA Specialist", "Quality Control Analyst", "Senior Manager, Quality Assurance", "Validation Engineer"],
        "tasks": ["Manage CAPA, change control and deviations within the quality system.",
                  "Perform HPLC release testing and environmental monitoring in the QC laboratory.",
                  "Lead equipment qualification and computer systems validation."],
        "mean_days": 30, "degree": "Bachelor's degree in a scientific discipline",
    },
    "data_computational": {
        "titles": ["Data Scientist, {area}", "Senior Biostatistician", "Computational Biologist", "Machine Learning Engineer, Drug Discovery"],
        "tasks": ["Build machine learning models in Python and PyTorch on multi-omics data.",
                  "Write statistical analysis plans and perform survival analysis in R and SAS.",
                  "Develop bioinformatics pipelines for single-cell RNA-seq on AWS."],
        "mean_days": 60, "degree": "PhD or MS in statistics, computer science or bioinformatics",
    },
    "commercial": {
        "titles": ["Territory Sales Representative, {area}", "Brand Manager, {area}", "Key Account Manager", "Market Access Director"],
        "tasks": ["Engage healthcare professionals in your territory and meet sales targets.",
                  "Own the brand strategy and omnichannel marketing campaigns for a product launch.",
                  "Lead market access, pricing and reimbursement discussions with payers."],
        "mean_days": 20, "degree": "Bachelor's degree",
    },
}
_AREAS = ["Oncology", "Immunology", "Neuroscience", "Cardiometabolic", "Rare Disease"]
_MODS = {
    "small_molecule": ("Small Molecule", "You will work on small molecule programs with medicinal chemistry teams."),
    "monoclonal_antibody": ("Antibody", "You will advance monoclonal antibody and bispecific programs."),
    "cell_therapy": ("Cell Therapy", "You will contribute to CAR-T cell therapy programs."),
    "rna_therapeutics": ("RNA", "You will develop siRNA and mRNA therapeutics using lipid nanoparticles."),
    "radiopharmaceutical": ("Radiopharmaceutical", "You will work on radioligand and radiopharmaceutical candidates."),
    "adc": ("ADC", "You will design antibody-drug conjugates and optimise linker-payload chemistry."),
}


@dataclass
class _Company:
    slug: str
    name: str
    sites: list[str]
    arrivals_per_day: float
    initial: int
    mod_weights: dict[str, float]
    boilerplate: str


_COMPANIES = [
    _Company("demo-alpha", "Demo Alpha Pharma (synthetic)", ["Boston, MA", "San Diego, CA", "Basel, Switzerland"],
             6.0, 110, {"small_molecule": 4, "monoclonal_antibody": 3, "adc": 2, "cell_therapy": 1}, "Alpha"),
    _Company("demo-beta", "Demo Beta Biologics (synthetic)", ["Indianapolis, IN", "Cambridge, MA", "Cork, Ireland"],
             4.5, 80, {"monoclonal_antibody": 4, "rna_therapeutics": 2, "small_molecule": 2, "radiopharmaceutical": 0.3}, "Beta"),
    _Company("demo-gamma", "Demo Gamma Therapeutics (synthetic)", ["South San Francisco, CA", "London, United Kingdom"],
             3.0, 60, {"cell_therapy": 4, "rna_therapeutics": 3, "small_molecule": 1}, "Gamma"),
]


def _boilerplate(brand: str) -> list[str]:
    return [
        f"About {brand}: {brand} is a fictional company that exists only in this simulated demo "
        f"dataset ({MARKER}). It discovers and develops imaginary medicines.",
        f"{brand} is an equal opportunity employer and does not discriminate on the basis of race, "
        "colour, religion, sex, national origin, age, disability or protected veteran status.",
        "Benefits include medical, dental and vision coverage, a 401(k) plan with company match, "
        "paid time off and parental leave.",
    ]


class _Generator:
    def __init__(self, company: _Company, rng: random.Random) -> None:
        self.c = company
        self.rng = rng
        self.counter = 0

    def new_posting(self, day: dt.date, mod_weights: dict[str, float] | None = None,
                    posted: dt.date | None = None) -> tuple[Posting, int]:
        """Return a synthetic posting and its planned lifetime in days."""
        rng = self.rng
        self.counter += 1
        function = rng.choices(list(_FUNCTIONS), weights=[5, 3, 4, 2, 2, 3])[0]
        spec = _FUNCTIONS[function]
        weights = mod_weights or self.c.mod_weights
        mod = rng.choices(list(weights), weights=list(weights.values()))[0]
        mod_name, mod_sentence = _MODS[mod]
        area = rng.choice(_AREAS)
        title = rng.choice(spec["titles"]).format(area=area, mod=mod_name)  # type: ignore[arg-type]
        site = rng.choice(self.c.sites)
        years = rng.choice([1, 2, 3, 5, 8, 10])
        lo = rng.choice([70, 85, 100, 120, 150]) * 1000
        paragraphs = [
            f"{MARKER}: this description is synthetic. Role: {title} at {self.c.name}, {site}.",
            *rng.sample(spec["tasks"], k=min(2, len(spec["tasks"]))),  # type: ignore[arg-type]
            mod_sentence if function in ("research", "cmc_manufacturing", "data_computational", "clinical_development") else "",
            f"You will join the {area.lower()} team.",
            f"Requirements: {spec['degree']} with {years}+ years of relevant experience.",
        ]
        if "MA" in site or "CA" in site or "IN" in site:
            paragraphs.append(f"The salary range for this role is ${lo:,} - ${int(lo * 1.4):,} per year.")
        paragraphs += _boilerplate(self.c.boilerplate)
        text = "\n\n".join(p for p in paragraphs if p)
        mean_days = float(spec["mean_days"])  # type: ignore[arg-type]
        lifetime = max(2, round(rng.expovariate(1 / mean_days)))
        sid = f"SIM-{self.c.boilerplate[0]}{self.counter:05d}"
        posting = Posting(
            company=self.c.slug, ats="simulated", source_id=sid, req_id=sid, title=title,
            locations=parse_locations([site]), posted_date=posted or day,
            posted_date_precision=DatePrecision.EXACT, employment_type="full_time",
            department=function.replace("_", " ").title(),
            apply_url=f"https://example.invalid/{self.c.slug}/jobs/{sid}",
            description=text, description_hash=sha256_hex(text)[:32], detail_date=day,
            raw_hash=sha256_hex(sid)[:32],
        )
        return posting, lifetime


def _health(company: str, ats: str, day: dt.date, status: CrawlStatus, n: int, total: int | None,
            note: str) -> CrawlHealth:
    return CrawlHealth(
        company=company, ats=ats, crawl_date=day, status=status, runner="offline-demo",
        gated=status is CrawlStatus.GATED, reported_total=total, fetched=n,
        completeness=round(n / total, 4) if total else None, simulated=True,
        notes=[f"{MARKER}: simulated timeline, not a real crawl", note] if note else
              [f"{MARKER}: simulated timeline, not a real crawl"],
    )


def build_demo_snapshots(
    data_dir: Path | str, days: int = 28, seed: int = 7, fixtures_dir: Path | str = DEFAULT_FIXTURES
) -> SnapshotStore:
    """Write a simulated ``days``-long snapshot history into ``data_dir`` (wiped first)."""
    data_dir = Path(data_dir)
    existing = SnapshotStore(data_dir)
    if any(not h.simulated for h in existing.iter_health()):
        raise RuntimeError(
            f"{data_dir} contains real crawl data; the offline demo refuses to overwrite it. "
            "Use the default demo/ directory or an empty --data-dir."
        )
    for sub in ("snapshots", "descriptions", "features", "derived"):
        shutil.rmtree(data_dir / sub, ignore_errors=True)
    store = SnapshotStore(data_dir)
    rng = random.Random(seed)
    timeline = [DEMO_START + dt.timedelta(days=i) for i in range(days)]

    # ---- synthetic companies ------------------------------------------------------
    for company in _COMPANIES:
        gen = _Generator(company, rng)
        open_now: dict[str, tuple[Posting, dt.date]] = {}  # source_id -> (posting, close day)
        pending_reposts: list[tuple[dt.date, Posting]] = []
        for _ in range(company.initial):  # stock already open before the first crawl
            age = rng.randint(1, 60)
            p, life = gen.new_posting(timeline[0], posted=timeline[0] - dt.timedelta(days=age))
            # condition on survival to day 0 (memoryless for the exponential draw)
            open_now[p.source_id] = (p, timeline[0] + dt.timedelta(days=life))
        for i, day in enumerate(timeline):
            # planted shift: starts with the "recent" window used by the shift-alert stage
            shift = company.slug == "demo-beta" and i >= days - max(7, (days - 1) // 3)
            weights = {**company.mod_weights, "radiopharmaceutical": 6.0} if shift else None
            if i > 0:
                for _ in range(_poisson(rng, company.arrivals_per_day)):
                    p, life = gen.new_posting(day, weights)
                    open_now[p.source_id] = (p, day + dt.timedelta(days=life))
                    if rng.random() < 0.04 and len(p.locations) == 1:  # multi-location duplicate
                        other = rng.choice([s for s in company.sites if s != p.locations[0].raw])
                        gen.counter += 1
                        sid = f"SIM-{company.boilerplate[0]}{gen.counter:05d}"
                        twin = p.model_copy(update={
                            "source_id": sid, "req_id": sid, "locations": parse_locations([other]),
                            "apply_url": f"https://example.invalid/{company.slug}/jobs/{sid}",
                        })
                        open_now[sid] = (twin, day + dt.timedelta(days=life))
                for when, old in [r for r in pending_reposts if r[0] == day]:
                    gen.counter += 1
                    sid = f"SIM-{company.boilerplate[0]}{gen.counter:05d}"
                    text = (old.description or "") + "\n\nThis role has been re-opened."
                    repost = old.model_copy(update={
                        "source_id": sid, "req_id": sid, "posted_date": when, "detail_date": when,
                        "description": text, "description_hash": sha256_hex(text)[:32],
                        "apply_url": f"https://example.invalid/{company.slug}/jobs/{sid}",
                    })
                    open_now[sid] = (repost, when + dt.timedelta(days=rng.randint(10, 40)))
            for sid, (p, close) in list(open_now.items()):  # closures
                if close <= day:
                    del open_now[sid]
                    if rng.random() < 0.08:
                        pending_reposts.append((day + dt.timedelta(days=rng.randint(2, 6)), p))
            for sid, (p, close) in list(open_now.items()):  # edits
                if rng.random() < 0.004:
                    text = (p.description or "") + "\n\nUpdated: hybrid working is possible for this role."
                    open_now[sid] = (p.model_copy(update={
                        "description": text, "description_hash": sha256_hex(text)[:32],
                        "remote": "hybrid", "detail_date": day}), close)
            postings = [p for p, _ in open_now.values()]
            status, note, seen = CrawlStatus.COMPLETE, "", postings
            if company.slug == "demo-alpha" and i == 9:
                status, note, seen = CrawlStatus.FAILED, "simulated outage: HTTP 503", []
            elif company.slug == "demo-alpha" and i == 16:
                status, note = CrawlStatus.PARTIAL, "simulated partial crawl: 60% of postings fetched"
                seen = rng.sample(postings, k=int(0.6 * len(postings)))
            elif company.slug == "demo-gamma" and i in (12, 13):
                status, note, seen = CrawlStatus.GATED, "simulated gate: HTTP 429 challenge page", []
            total = len(postings) if status in (CrawlStatus.COMPLETE, CrawlStatus.PARTIAL) else None
            store.write(_health(company.slug, "simulated", day, status, len(seen), total, note),
                        seen if status in (CrawlStatus.COMPLETE, CrawlStatus.PARTIAL) else None)

    # ---- real fixture postings on a simulated timeline -----------------------------
    try:
        fixture_postings = replay_all(Path(fixtures_dir))
    except Exception as exc:  # pragma: no cover - the demo must not die on fixture problems
        log.warning("fixture replay skipped: %s", exc)
        fixture_postings = {}
    for slug, postings in sorted(fixture_postings.items()):
        if not postings:
            continue
        ats = postings[0].ats
        for i, day in enumerate(timeline):
            # one posting "closes" a third of the way through; the rest stay open
            seen = [p for j, p in enumerate(postings) if not (j == len(postings) - 1 and len(postings) > 1 and i >= days // 3)]
            store.write(
                _health(slug, ats, day, CrawlStatus.COMPLETE, len(seen), len(seen),
                        "real fixture payloads; presence over time is simulated"),
                seen,
            )
    log.info("offline demo: wrote %d simulated days to %s", days, data_dir)
    return store


def _poisson(rng: random.Random, lam: float) -> int:
    """Knuth's algorithm; fine for small rates."""
    import math

    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1
