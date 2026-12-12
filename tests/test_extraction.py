from __future__ import annotations

import math

import pytest

from talent_atlas.extract.boilerplate import fit_boilerplate
from talent_atlas.extract.classify import (
    FUNCTIONS,
    SENIORITY,
    classify_function_rule,
    classify_rules,
    classify_seniority,
    cross_validate_function_model,
    evaluate_rules_on_gold,
    load_gold_titles,
    score_predictions,
    train_function_model,
)
from talent_atlas.extract.fightin_words import distinctive_terms, log_odds_dirichlet, tokenize
from talent_atlas.extract.ontology import Ontology, default_ontology, is_negated
from talent_atlas.extract.requirements import parse_requirements
from talent_atlas.extract.salary import parse_salary


# ---------------------------------------------------------------- classification
@pytest.mark.parametrize(
    ("title", "function", "seniority"),
    [
        ("Senior Scientist, Oncology Discovery", "research", "senior"),
        ("Principal Scientist - Protein Engineering", "research", "principal"),
        ("Postdoctoral Fellow, Computational Biology", "data_computational", "postdoc"),
        ("Associate Director, Clinical Operations", "clinical_development", "director"),
        ("Clinical Research Associate II", "clinical_development", "entry"),
        ("Director, Regulatory Affairs CMC", "regulatory", "director"),
        ("Medical Science Liaison - Hematology", "medical_affairs", "mid"),
        ("Pharmacovigilance Scientist", "safety_pv", "mid"),
        ("QC Analyst I", "quality", "entry"),
        ("Manufacturing Technician II", "cmc_manufacturing", "entry"),
        ("Senior Biostatistician", "data_computational", "senior"),
        ("Territory Sales Representative, Dermatology", "commercial", "mid"),
        ("Vice President, Commercial Strategy", "commercial", "executive"),
        ("Software Engineer, Lab Automation Platforms", "engineering_it", "mid"),  # was cmc_manufacturing before review round 1
        ("Senior Financial Analyst", "corporate", "senior"),
        ("Summer Intern - Process Development", "cmc_manufacturing", "intern"),
    ],
)
def test_rule_classifier(title, function, seniority):
    label = classify_rules(title)
    assert (label.function, label.seniority) == (function, seniority)
    assert label.function in FUNCTIONS and label.seniority in SENIORITY


def test_department_is_a_fallback_only():
    assert classify_function_rule("Specialist III", "Research & Development") == ("research", "department_rule")
    assert classify_function_rule("Senior Scientist", "Sales") == ("research", "title_rule")
    assert classify_function_rule("Wizard", None) == ("other", "none")
    assert classify_seniority("Wizard") == "unknown"


def test_score_predictions_by_hand():
    gold = ["a", "a", "a", "b"]
    pred = ["a", "a", "b", "b"]
    s = score_predictions(gold, pred)
    assert s["accuracy"] == 0.75
    assert s["per_class"]["a"] == {"precision": 1.0, "recall": 0.667, "f1": 0.8, "support": 3}
    assert s["per_class"]["b"] == {"precision": 0.5, "recall": 1.0, "f1": 0.667, "support": 1}
    assert s["macro_f1"] == pytest.approx((0.8 + 2 / 3) / 2, abs=1e-3)


def test_gold_titles_are_valid_and_rules_beat_a_sane_floor():
    gold = load_gold_titles()
    assert len(gold) >= 100
    assert {g["function"] for g in gold} <= set(FUNCTIONS)
    assert {g["seniority"] for g in gold} <= set(SENIORITY)
    result = evaluate_rules_on_gold(gold)
    # A regression guard, not a claim of quality: see docs/methodology.md for the numbers.
    assert result["function"]["accuracy"] >= 0.75
    assert result["seniority"]["accuracy"] >= 0.75


def _synthetic_corpus():
    """SYNTHETIC labelled mini-corpus: 3 functions x 4 companies x 10 documents."""
    vocab = {
        "research": "assay cell culture flow cytometry in vivo pharmacology antibody discovery",
        "commercial": "sales territory customers healthcare professionals brand launch targets",
        "quality": "gmp deviations capa batch release audit quality systems validation",
    }
    titles, texts, labels, groups = [], [], [], []
    for company in ("c1", "c2", "c3", "c4"):
        for label, words in vocab.items():
            for i in range(10):
                titles.append(f"Role {i}")
                texts.append(f"{words} {company} boilerplate about {company} {words.split()[i % 5]}")
                labels.append(label)
                groups.append(company)
    return titles, texts, labels, groups


def test_function_model_learns_and_grouped_cv_reports_scores():
    titles, texts, labels, groups = _synthetic_corpus()
    model = train_function_model(titles, texts, labels)
    assert model is not None
    pred, conf = model.predict(["Role x"], ["we run flow cytometry and cell culture for antibody discovery"])
    assert pred == ["research"] and conf[0] > 0.5
    cv = cross_validate_function_model(titles, texts, labels, groups)
    assert cv["cv"].startswith("GroupKFold") and cv["n"] == 120
    assert cv["accuracy"] > 0.95 and set(cv["per_class"]) == {"research", "commercial", "quality"}


def test_function_model_refuses_tiny_data():
    assert train_function_model(["a"] * 10, ["x"] * 10, ["research"] * 10) is None


# ---------------------------------------------------------------- ontology
def test_ontology_loads_and_patterns_compile():
    onto = default_ontology()
    facets = {c.facet for c in onto.concepts}
    assert facets == {"modality", "skill", "therapeutic_area"}
    assert len(onto.concepts) >= 70
    assert len({(c.facet, c.concept_id) for c in onto.concepts}) == len(onto.concepts)


def _ids(hits, facet):
    return {h.concept_id for h in hits if h.facet == facet}


def test_ontology_matches_synonyms_and_title():
    onto = default_ontology()
    hits = onto.match(
        "Senior Scientist, CAR-T Process Development",
        "You will develop lentiviral vector processes for chimeric antigen receptor programs, "
        "run flow cytometry (FACS) and qPCR assays, and support IND filings in oncology.",
    )
    assert {"cell_therapy", "gene_therapy"} <= _ids(hits, "modality")
    assert {"flow_cytometry", "pcr", "regulatory", "process_dev"} <= _ids(hits, "skill")
    assert "oncology" in _ids(hits, "therapeutic_area")
    cell = next(h for h in hits if h.concept_id == "cell_therapy")
    assert cell.in_title and cell.count >= 2


def test_ontology_acronyms_are_case_sensitive_and_bounded():
    onto = default_ontology()
    assert "adc" not in _ids(onto.match("", "We use an adc converter and madcap ideas."), "modality")
    assert "adc" in _ids(onto.match("", "Experience with ADCs is a plus."), "modality")
    assert "sas" not in _ids(onto.match("", "He sas down."), "skill")
    assert "sas" in _ids(onto.match("", "Programming in SAS and R, including tidyverse."), "skill")
    # "IND" the filing vs "Indianapolis, IND"/"individual"
    assert "regulatory" not in _ids(onto.match("", "An individual contributor in Indiana."), "skill")


def test_ontology_negation_filter():
    onto = default_ontology()
    assert "cell_therapy" not in _ids(onto.match("", "No prior cell therapy experience is required."), "modality")
    assert "cell_therapy" in _ids(onto.match("", "No travel. Cell therapy experience is required."), "modality")
    assert "vaccine" not in _ids(onto.match("", "This role does not involve vaccines."), "modality")
    assert is_negated("without CRISPR", 8) and not is_negated("with CRISPR", 5)


def test_custom_ontology_from_dict():
    onto = Ontology({"modality": {"x": {"label": "X", "patterns": ["foo\\w*", "cs:BAR"]}}})
    assert onto.match("", "foobar and BAR but not bar")[0].count == 2


# ---------------------------------------------------------------- boilerplate
def test_boilerplate_learned_from_repetition_and_pay_text_kept():
    eeo = "Acme is an equal opportunity employer and values diversity in all its forms across the company."
    about = "About Acme: we have been making imaginary medicines for patients around the world since 1900."
    docs = [f"{about}\n\nUnique duties number {i} involve oncology assay development.\n\n{eeo}" for i in range(12)]
    model = fit_boilerplate(docs)
    text = (f"{about}\n\nYou will build CAR-T processes.\n\n"
            f"The base salary range is $100,000 - $130,000 per year.\n\n{eeo}")
    core, pay, share = model.split(text)
    assert core == "You will build CAR-T processes."
    assert "$100,000 - $130,000" in pay
    assert 0.5 < share < 0.9


def test_generic_boilerplate_patterns_work_without_a_corpus():
    model = fit_boilerplate([])
    core, _, _ = model.split(
        "Design experiments in immunology.\n\nWe offer medical, dental and vision insurance, a 401(k) "
        "plan and paid time off to all eligible employees."
    )
    assert core == "Design experiments in immunology."


def test_short_repeated_headings_are_not_boilerplate():
    words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet"]
    docs = [f"Qualifications\n\nUnique text {w} about very specific {w} duties for this job." for w in words]
    assert fit_boilerplate(docs).keys == set()


# ---------------------------------------------------------------- requirements
def test_degree_and_years_parsing():
    r = parse_requirements("PhD in chemistry with 2+ years of industry experience, or MS with 5-8 years of experience.")
    assert r.degrees == ["doctorate", "masters"] and r.min_degree == "masters" and r.phd_mentioned
    assert (r.min_years, r.max_years) == (2, 8)
    r = parse_requirements("Bachelor's degree required; minimum of five years experience in GMP manufacturing.")
    assert r.min_degree == "bachelors" and r.min_years == 5
    r = parse_requirements("MD or PharmD required. At least 10 years of relevant experience.")
    assert set(r.degrees) == {"md", "pharmd"} and r.min_years == 10
    r = parse_requirements("High school diploma or GED and 1 year of experience.")
    assert r.min_degree == "high_school" and r.min_years == 1


def test_requirements_false_positive_guards():
    r = parse_requirements("Must be 18 years old. Our ms patients come first. Records kept for 7 years.")
    assert r.degrees == [] and r.min_years is None
    assert parse_requirements("").min_degree is None
    r = parse_requirements("BS/MS in biology and 3 years’ experience")
    assert set(r.degrees) == {"bachelors", "masters"} and r.min_years == 3


# ---------------------------------------------------------------- salary
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The salary range for this role is $120,000 - $150,000 per year.", (120000, 150000, "USD", "year")),
        ("Pay range: $120K–$150K", (120000, 150000, "USD", "year")),
        ("base pay USD 120,000 to 150,000", (120000, 150000, "USD", "year")),
        ("The base salary range is $98,400.00 to $164,000.00.", (98400, 164000, "USD", "year")),
        ("hourly rate of $45.50 - $60.25 per hour", (45.5, 60.25, "USD", "hour")),
        ("Annual Base Salary ranges from 570.200 DKK to 838.100 DKK", (570200, 838100, "DKK", "year")),
        ("Salary: €65,000 – €80,000", (65000, 80000, "EUR", "year")),
        ("Structured pay range: USD 90000 - 120000 per year.", (90000, 120000, "USD", "year")),
    ],
)
def test_salary_ranges(text, expected):
    s = parse_salary(text)
    assert s is not None
    assert (s.minimum, s.maximum, s.currency, s.period) == expected


def test_salary_annualises_hourly_and_rejects_non_salaries():
    s = parse_salary("hourly rate of $40.00 - $50.00 per hour")
    assert (s.annual_min, s.annual_max) == (83200.0, 104000.0)
    for text in ("a $1,000 - $5,000 sign-on bonus", "we serve 5,000 - 6,000 patients with pay",
                 "compensation range 100 - 200 pages", "revenue of $40 - $45 billion", ""):
        assert parse_salary(text) is None


# ---------------------------------------------------------------- Fightin' Words
def test_log_odds_dirichlet_hand_computed():
    # y_i = {a:3, b:1}, y_j = {a:1, b:3}, prior a_w = 1 each (a_0 = 2), n_i = n_j = 4
    # delta_a = ln(4/2) - ln(2/4) = 2 ln 2 ; var = 1/4 + 1/2 ; z = 2 ln 2 / sqrt(0.75)
    out = log_odds_dirichlet({"a": 3, "b": 1}, {"a": 1, "b": 3}, {"a": 1.0, "b": 1.0})
    delta, z = out["a"]
    assert delta == pytest.approx(2 * math.log(2))
    assert z == pytest.approx(2 * math.log(2) / math.sqrt(0.75))
    assert out["b"][0] == pytest.approx(-delta) and out["b"][1] == pytest.approx(-z)


def test_prior_shrinks_rare_words():
    weak = log_odds_dirichlet({"w": 1}, {"w": 0, "x": 1}, {"w": 0.5, "x": 0.5})["w"][1]
    strong = log_odds_dirichlet({"w": 100}, {"w": 0, "x": 100}, {"w": 0.5, "x": 0.5})["w"][1]
    assert 0 < weak < strong


def test_distinctive_terms_finds_group_vocabulary():
    groups = {
        "oncology_co": [tokenize("tumor immunology checkpoint antibody oncology assays")] * 8,
        "vaccine_co": [tokenize("vaccine adjuvant immunogenicity virology assays")] * 8,
    }
    out = distinctive_terms(groups, top_k=5, min_count=3, min_docs=3)
    assert "assays" not in {t.term for t in out["oncology_co"]}  # shared word carries no signal
    onc = {t.term for t in out["oncology_co"]}
    vac = {t.term for t in out["vaccine_co"]}
    assert onc and all(set(t.split()) <= {"tumor", "immunology", "checkpoint", "antibody", "oncology"} for t in onc)
    assert vac and all(set(t.split()) <= {"vaccine", "adjuvant", "immunogenicity", "virology"} for t in vac)
    assert all(t.z > 0 for t in out["vaccine_co"])


def test_tokenize_stopwords_and_bigrams():
    toks = tokenize("Experience with the CAR-T and mRNA platforms")
    assert "car-t" in toks and "mrna" in toks and "the" not in toks and "experience" not in toks
    assert "car-t mrna" in toks


def test_salary_rejects_implausible_amounts():
    assert parse_salary("investment and pay of $160,000,000 - $190,000,000 for the new site") is None
    assert parse_salary("Annual salary: JPY 6,000,000 - 9,000,000").currency == "JPY"


def test_distinctive_terms_fast_path_equals_reference_formula():
    from collections import Counter

    groups = {
        "a": [["x", "x", "y", "shared"], ["x", "z", "shared"], ["x", "y"]] * 3,
        "b": [["y", "y", "z", "shared"], ["z", "z", "shared"], ["y", "w"]] * 3,
        "c": [["w", "w", "x", "shared"], ["w", "shared"], ["w", "z"]] * 3,
    }
    out = distinctive_terms(groups, top_k=50, prior_scale=10.0, min_count=1, min_docs=1)
    total = Counter(t for docs in groups.values() for d in docs for t in d)
    n_total = sum(total.values())
    prior = {w: 10.0 * n / n_total for w, n in total.items()}
    for g, docs in groups.items():
        c_g = Counter(t for d in docs for t in d)
        reference = log_odds_dirichlet(c_g, total - c_g, prior)
        assert out[g], g
        for term in out[g]:
            delta, z = reference[term.term]
            assert term.delta == pytest.approx(delta) and term.z == pytest.approx(z)
            assert term.count_group == c_g[term.term]
            assert term.count_rest == total[term.term] - c_g[term.term]
