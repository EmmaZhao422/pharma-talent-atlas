"""Regression tests for the systematic tagging errors found in review round 1.

Source of every case: the AI-judged validation samples of real postings from the 2026-12-12
crawl (docs/reviews/2026-12-12-round1.md, section 5; labels in
docs/reviews/validation_2026-12-12.csv). Titles and departments are quoted as crawled; the
description snippets are short paraphrases of the phrases that triggered the error (no
description text is committed).
"""

from __future__ import annotations

import pytest

from talent_atlas.extract.boilerplate import fit_boilerplate, title_stem
from talent_atlas.extract.classify import classify_rules
from talent_atlas.extract.ontology import Ontology
from talent_atlas.extract.requirements import parse_requirements
from talent_atlas.textutil import detect_language, is_english

ONTO = Ontology.load()


def modalities(text: str, title: str = "") -> set[str]:
    return {h.concept_id for h in ONTO.match(title, text) if h.facet == "modality"}


# --------------------------------------------------------------------------- function family
@pytest.mark.parametrize(
    ("title", "department", "function"),
    [
        # plasma-donation-centre staff were all "cmc_manufacturing" (5 of 13 sampled CMC postings)
        ("Phlebotomist", None, "donor_center"),
        ("Donor Center Technician", None, "donor_center"),
        ("Medical Screener - Reception Technician (Customer Service)", None, "donor_center"),
        ("Medical Staff Associate - LPN/LVN/EMT/Paramedic", None, "donor_center"),
        ("Assistant Center Manager", None, "donor_center"),
        ("Call Center Manager", None, "other"),  # ... but not every "center manager"
        # a generic word early in the rule list used to win over the actual job
        ("Senior Manager, North America Commercial IT Biosimilars Solutions", "Information Technology", "engineering_it"),
        ("Lab IT System Engineer", "Information Technology", "engineering_it"),
        ("Sr Director, Head of Data Office – R&D", "Data Analytics & Computational Sciences", "data_computational"),
        ("Associate Director, Government Contracting and Analytics", None, "commercial"),
        ("Medical Value and Health Information Technology (MVHIT) Manager - Health IT Liaison - South Central", None, "medical_affairs"),
        ("Software Engineer, Lab Automation Platforms", None, "engineering_it"),
        # "development" in a department name is not clinical development
        ("StartUp China - Dia ADI & Reagent APAC", "Vocational & Development Programs", "other"),
        ("Analyst", "Business Development", "other"),
        ("Clinical Scientist", "Clinical Development", "clinical_development"),
        # found in the held-out sample: weak title words yield to the department
        ("Program Manager, MES", "Operations", "cmc_manufacturing"),
        ("Manager, Product Training – Oncology (HCC)", "Sales", "commercial"),
        ("Senior Director, Head of US Oncology Brand Communications & Cell Therapy", None, "corporate"),
        ("Scientific Communications Manager", None, "medical_affairs"),
        ("Senior Financial Analyst", "Operations", "corporate"),  # a strong corporate word stays
        # non-English titles that used to fall into "other"
        ("医药代表-成都2", None, "commercial"),
        ("Műszaki raktáros (üzemi)", None, "cmc_manufacturing"),
        ("DSHQ　コンプライアンス推進担当（ASCAビジネスユニット）", None, "corporate"),
        ("Head of Sales (Inflammation)  (w/m/d) Berlin Innendienst", None, "commercial"),
        ("Technicien Ordonnancement et Planification (H/F)", None, "cmc_manufacturing"),
    ],
)
def test_function_rules_reviewed_cases(title, department, function):
    assert classify_rules(title, department).function == function


# --------------------------------------------------------------------------- seniority
@pytest.mark.parametrize(
    ("title", "seniority"),
    [
        ("Regional Account Manager, US HPP, Detroit MI", "mid"),  # a sales representative
        ("Specialty Business Manager, Dermatology - Asheville, NC", "mid"),
        ("Oncology Account Manager (Solid Tumor) New Orleans, Louisiana", "mid"),
        ("District Sales Manager", "manager"),  # a real people manager stays one
        ("Head of Sales (Inflammation)  (w/m/d) Berlin Innendienst", "director"),  # was executive
        ("Global Head of Oncology Research", "executive"),
        ("Vice President, Head of Regulatory Affairs", "executive"),
        ("Deputy General Manager - Production Head  (LCO)", "director"),  # Indian grade title
        ("Management Trainee Operations", "entry"),  # was intern
        ("Research and Development (R&D) Graduate programme – Chemistry", "entry"),  # was intern
        ("Local Marketing Intern", "intern"),
        ("Duales Studium zum Bachelor of Engineering Elektrotechnik (alle Geschlechter)", "intern"),
        ("Medical Staff Associate - LPN/LVN/EMT/Paramedic", "entry"),  # "staff" was read as a level
        ("Staff Scientist, Protein Sciences", "principal"),
        ("Phlebotomist", "entry"),  # was unknown
        ("JEFE SAC METROLOGIA Y FACILITIES", "manager"),
        ("采购经理", "manager"),
        ("医药代表-成都2", "mid"),
    ],
)
def test_seniority_rules_reviewed_cases(title, seniority):
    assert classify_rules(title).seniority == seniority


# --------------------------------------------------------------------------- modality
@pytest.mark.parametrize(
    "text",
    [
        # every wrong modality tag in the first sample was one of these shapes
        "Minimum 5 years Pharmaceutical or Equivalent Experience (e.g. Biotech or Medical Device)",
        "Experience in pharma, biotech or medical device sales.",
        "a scientific field that is not sales related (pharmaceutical, biotech, or medical devices).",
        "7+ years of experience in the pharmaceutical, biotech, medical devices, life sciences industry",
        "experience working within the medical device and/or pharmaceutical industry across disease areas",
        "Clinical development experience in the pharmaceutical or vaccine industry (ideally 3-5+ years)",
        "to deliver differentiated medicines/vaccines of value to patients",
        "demand and financial forecasts for innovative medicines and vaccines. Working with Marketing",
        "Our portfolio of technologies spans the spectrum of healthcare, with leading businesses and products in "
        "diagnostics, medical devices, nutritionals and branded generic medicines.",
        "The company serves the Irish market with a diverse range of healthcare products including diagnostics, "
        "diabetes care, medical devices and nutritional products.",
        "nous permet d'inventer des médicaments et des vaccins qui protègent des millions de personnes",
        "Assist in employee training. Administer employee Hepatitis Vaccine program.",
        "COVID-19 vaccine requirement: proof of vaccination is required; you must be fully vaccinated.",
    ],
)
def test_industry_lists_and_company_blurbs_are_not_modalities(text):
    assert modalities(text) == set()


def test_real_modality_content_is_still_tagged():
    assert modalities("You will develop mRNA vaccines against RSV and characterise adjuvants.") == {
        "rna_therapeutics", "vaccine"}
    assert modalities("deliver biologics products to patients, including mAb, ADC and cell & gene therapies") == {
        "monoclonal_antibody", "adc", "cell_therapy", "gene_therapy"}
    assert modalities("Design of catheters and Class III devices under ISO 13485.") == {"medical_device"}
    assert modalities("Develop the autoinjector and prefilled syringe combination product") == {"drug_device"}
    assert modalities("", "Director, Theranostics Marketing Strategy - Radioligand Imaging") == {"radiopharmaceutical"}
    assert modalities("Join our radioligand therapy manufacturing site, where we produce lutetium-based medicines.") == {
        "radiopharmaceutical"}
    assert "in_vivo_cell_therapy" in modalities("We are building an in vivo CAR-T platform using targeted LNPs")
    # found in the use-case test: the guard must not apply to titles, and "sales" is not a sector word
    assert modalities("", "req 10094887 radioligand therapies rlt sales specialist long island") == {"radiopharmaceutical"}
    assert modalities("", "Vaccines Sales Representative - Ohio") == {"vaccine"}
    assert "vaccine" in modalities("You will be responsible for vaccine sales in the territory.")
    assert modalities("", "Senior Scientist, In Vitro & In Vivo Cell Therapy Pharmacology") == {"cell_therapy"}
    assert "in_vivo_cell_therapy" in modalities("Knowledge of ex-vivo and in-vivo cell therapy technologies")
    assert "cell_therapy" in modalities("mAbs, vaccines, mRNA, and cell and/or gene therapies")
    assert "peptide" in modalities("early phase synthetic small molecule, synthetic peptide and siRNA programs")


def test_modality_labels_contain_the_words_people_search_for():
    labels = {cid: label.lower() for (facet, cid), label in ONTO.labels().items() if facet == "modality"}
    for cid, word in [("radiopharmaceutical", "radioligand"), ("cell_therapy", "car-t"), ("adc", "adc"),
                      ("rna_therapeutics", "mrna"), ("gene_therapy", "aav"), ("in_vivo_cell_therapy", "in vivo car-t")]:
        assert word in labels[cid], (cid, word)
    assert modalities("Entwicklung von Impfstoffen und Zelltherapien") == {"vaccine", "cell_therapy"}
    assert modalities("", "疫苗事业部-Commercial Intern-广州") == {"vaccine"}


# --------------------------------------------------------------------------- degrees
@pytest.mark.parametrize(
    ("text", "min_degree"),
    [
        # the ladder: high school was dropped whenever another degree was mentioned
        ("Bachelor's degree OR Associate's degree and 6 months of experience OR High school diploma / GED and 2 years", "high_school"),
        ("Bachelor's Degree with at least 2 years Sales experience OR a minimum of high school diploma with at least 6 years", "high_school"),
        ("We run high school outreach programmes. PhD in chemistry required.", "doctorate"),
        # "physician" is not an MD requirement
        ("experience such as physician/account-based selling. Bachelor's degree required", "bachelors"),
        ("Graduation from a paramedic, nursing, physician assistant or chiropractic program", None),
        # a bare "Master" is not a master's degree
        ("SAP input. Manage Master code and data. Master Data Management (MDM). Scrum Master.", None),
        ("Masters with 4 years of experience or Bachelor's degree with 5 years", "bachelors"),
        # list forms and state lists
        ("Scientific degree (eg, BS, MS, RN, PharmD, PhD, MD) or other degree", "bachelors"),
        ("Territory to include TX, LA, AR, MS, OK. Doctorate degree required.", "doctorate"),
        ("Experience with LC/MS, MS/MS and multiple sclerosis (MS) is a plus", None),
        ("BS/MS in biology and 3 years' experience", "bachelors"),
        # other languages
        ("应聘者需要有医药及相关专业大专以上学历", "associate"),
        ("教育背景:本科", "bachelors"),
        ("Abgeschlossenes Studium der Pharmazie; Promotion in Chemie von Vorteil", "bachelors"),
        ("Formation Bac+5 (école d'ingénieur ou Master 2) en chimie", "masters"),
        ("Licenciatura en Química; maestría deseable", "bachelors"),
        ("B.Pharm / M.Pharm in Pharmaceutical Sciences", "bachelors"),
    ],
)
def test_degree_parser_reviewed_cases(text, min_degree):
    assert parse_requirements(text).min_degree == min_degree


def test_physician_offices_do_not_raise_max_degree_to_md():
    r = parse_requirements("educating targeted physician offices. Required: Bachelors degree - BA/BS")
    assert (r.min_degree, r.max_degree) == ("bachelors", "bachelors")


# --------------------------------------------------------------------------- language
def test_cjk_text_with_an_english_header_is_not_english():
    text = "The Position 职务描述: 您是谁 您负责管理内外部资源,服务客户,传递产品科学信息,收集需求和反馈,最终提高患者获益。 您的机会: 规范诊疗 基于公司相关产品策略"
    assert not is_english(text) and detect_language(text) == "zh"


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("We are looking for a scientist to join our team and you will work with the best of our people.", "en"),
        ("Als Head of Sales sind Sie Mitglied des Leitungsteams und verantworten die Umsetzung der Strategie mit dem Team.", "de"),
        ("Vous serez responsable de la mise en œuvre de la stratégie et vous travaillerez avec les équipes du site.", "fr"),
        ("En la empresa promovemos la igualdad de oportunidades para todas las personas con una discapacidad.", "es"),
        ("組織名 事業推進部 募集背景と候補者への期待 グローバル展開を加速するビジネスユニットにおいて", "ja"),
        ("여러분만의 특별한 재능으로 함께 마법을 펼쳐보세요 커리어 여정을 계속해서 탐험하고", "ko"),
        ("Scientist", "und"),
    ],
)
def test_detect_language(text, lang):
    assert detect_language(text) == lang


# --------------------------------------------------------------------------- boilerplate
def test_strict_boilerplate_removes_blurbs_that_recur_across_kinds_of_job_only():
    import itertools

    words = ["".join(p) for p in itertools.product("bcdfghjklm", "aeiou", "nprst", "aeiou")]  # 1,250 distinct pseudo-words
    blurb = "Connect with us on social media and learn more about our benefits, culture and values today."
    site = "You will join our radioligand therapy plant, which supplies patients in thirty countries."
    duties = "Call on dermatology practices in the territory and present approved product information."
    texts, stems = [], []
    for i in range(170):  # 170 different kinds of job; 20 of them (10%) carry a regional blurb
        own = f"The {words[i]} {words[i + 300]} role covers {words[i + 600]} work that no other posting describes."
        extra = (f"\n\n{blurb}" if i < 20 else "") + (f"\n\n{site}" if 20 <= i < 23 else "")
        texts.append(own + extra)
        stems.append({title_stem(f"{words[i]} {words[i + 300]} specialist")})
    for i in range(30):  # one job advertised in 30 territories (15% of the corpus), a single stem
        texts.append(f"{duties}\n\nThe territory is {words[i + 900]} {words[i + 950]} and surrounding counties.")
        stems.append({title_stem("Specialty Representative, Dermatology")})
    model = fit_boilerplate(texts, stems=stems)
    assert not model.keys  # nothing reaches the 20%-of-documents bar
    # the blurb sits in 10% of the postings but under 20 unrelated kinds of job: strict boilerplate
    assert blurb in model.split(texts[0])[0]
    assert blurb not in model.split(texts[0], strict=True)[0]
    # duties repeated 30 times under one kind of job are job content in both modes
    assert duties in model.split(texts[-1])[0] and duties in model.split(texts[-1], strict=True)[0]
    # a site description shared by three postings is content in both modes
    assert site in model.split(texts[21], strict=True)[0]
