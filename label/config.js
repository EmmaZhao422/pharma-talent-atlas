/* Pharma Talent Atlas: what the labeling page asks. Engine: label.js.
   Values are the tagger's vocabularies: FUNCTIONS and SENIORITY in
   src/talent_atlas/extract/classify.py, the degree levels of docs/methodology.md 3.4 and
   the modality concepts of resources/ontology.yaml (tests/test_human_labels.py checks
   that they match). The one-line definitions were written on 2026-12-14 by Claude (an AI
   model) from docs/methodology.md 3.2 and the rule comments; a person who disagrees with
   one should change it here and in docs/methodology.md. */
window.LABEL_CONFIG = {
  project: "pharma-talent-atlas",
  short: "talent-atlas",
  sheet: "sheet.json",
  themeKey: "atlas-theme",
  display: [
    { key: "company", label: "Company" },
    { key: "location", label: "Location" }
  ],
  summaryKey: null,
  itemNote: "No description text is stored in this repository (it is not redistributed). Open the posting and read it there: the title alone is not enough for degree and modality.",
  linkLabel: "Open the original posting ↗",
  fields: [
    { id: "function", kind: "single", label: "Function family",
      hint: "What kind of work is the job? Exactly one.",
      options: [
        { v: "research", label: "Research", def: "Discovery and preclinical science: biology, chemistry, pharmacology, translational labs." },
        { v: "clinical_development", label: "Clinical development", def: "Running and designing clinical trials: clinical operations, clinical science, trial management." },
        { v: "cmc_manufacturing", label: "CMC / manufacturing", def: "Making the product: process development, production, supply chain, packaging, plant maintenance." },
        { v: "quality", label: "Quality", def: "Quality assurance and quality control, validation, GMP compliance, batch release." },
        { v: "regulatory", label: "Regulatory", def: "Regulatory affairs: submissions, labelling, agency contact." },
        { v: "medical_affairs", label: "Medical affairs", def: "Medical science liaisons, medical information, medical advisers, health-economics evidence for physicians." },
        { v: "safety_pv", label: "Safety / pharmacovigilance", def: "Drug safety, adverse-event case processing, safety surveillance." },
        { v: "data_computational", label: "Data / computational", def: "Biostatistics, statistical programming, data science, bioinformatics, AI and machine learning." },
        { v: "commercial", label: "Commercial", def: "Sales, marketing, market access, account and brand management, business development." },
        { v: "engineering_it", label: "Engineering / IT", def: "Software, IT systems, automation, facilities and equipment engineering." },
        { v: "corporate", label: "Corporate", def: "Finance, HR, legal, procurement, communications, administration." },
        { v: "donor_center", label: "Donor centre", def: "Plasma-donation-centre staff: phlebotomists, donor-centre technicians, medical screeners." },
        { v: "other", label: "Other", def: "None of the above fits." }
      ] },
    { id: "seniority", kind: "single", label: "Seniority",
      hint: "Two conventions are yours to settle (earlier AI labels disagree): is a sales “Key Account Manager” or “Territory Manager” without a team a manager or mid-level? Is “Head of” a local unit a director or an executive? Choose what you think is right and stay consistent.",
      options: [
        { v: "intern", label: "Intern", def: "Internship, working student, co-op, thesis placement." },
        { v: "postdoc", label: "Postdoc", def: "Postdoctoral fellow or researcher." },
        { v: "entry", label: "Entry", def: "Associate, assistant, junior, technician, operator, trainee and graduate programmes." },
        { v: "mid", label: "Mid", def: "Experienced individual contributor without “senior”: scientist, engineer, specialist, analyst, representative." },
        { v: "senior", label: "Senior", def: "Senior individual contributor (“Senior”, “Sr.”, level III or IV)." },
        { v: "principal", label: "Principal", def: "Principal, staff, distinguished, fellow, expert: the top individual-contributor grades." },
        { v: "manager", label: "Manager", def: "Manager, supervisor, team lead." },
        { v: "director", label: "Director", def: "Director, associate or senior director, head of a function or site." },
        { v: "executive", label: "Executive", def: "Vice president, C-level, president, general manager, global head." },
        { v: "cant_tell", label: "Can't tell", def: "Neither the title nor the posting says." }
      ] },
    { id: "min_degree", kind: "single", label: "Lowest degree that qualifies",
      hint: "The lowest level the posting accepts. “Bachelor's and 2 years, or high school diploma and 6 years” is high school. A degree that is only “preferred” does not count as the minimum.",
      options: [
        { v: "high_school", label: "High school", def: "High-school diploma, GED or equivalent." },
        { v: "associate", label: "Associate", def: "Associate degree, vocational diploma or completed apprenticeship." },
        { v: "bachelors", label: "Bachelor's", def: "BA, BS, BSc, “university degree”." },
        { v: "masters", label: "Master's", def: "MS, MSc, MA, MBA, Diplom." },
        { v: "doctorate", label: "Doctorate", def: "PhD or equivalent research doctorate." },
        { v: "md", label: "MD", def: "Medical degree (physician)." },
        { v: "pharmd", label: "PharmD", def: "Doctor of pharmacy." },
        { v: "dvm", label: "DVM", def: "Veterinary degree." },
        { v: "jd", label: "JD", def: "Law degree." },
        { v: "none_stated", label: "None stated", def: "You read the posting and it names no degree." },
        { v: "cant_tell", label: "Can't tell", def: "Could not read the requirements (posting gone, teaser only, language)." }
      ] },
    { id: "modality", kind: "multi", label: "Modality tags",
      hint: "Tick a kind of medicine or product if the job itself works on or with it. A sentence about the whole company (“a leader in vaccines and oncology”) or a list of industries does not count. Most postings have none.",
      options: [
        { v: "small_molecule", label: "Small molecules" },
        { v: "protein_degrader", label: "Targeted protein degradation (PROTAC, molecular glue)" },
        { v: "monoclonal_antibody", label: "Antibodies / biologics (mAb, bispecific)" },
        { v: "adc", label: "Antibody-drug conjugates (ADC)" },
        { v: "cell_therapy", label: "Cell therapy (CAR-T, TCR-T, iPSC)" },
        { v: "in_vivo_cell_therapy", label: "In vivo cell therapy (in vivo CAR-T)" },
        { v: "gene_therapy", label: "Gene therapy (AAV, lentiviral vectors)" },
        { v: "gene_editing", label: "Gene editing (CRISPR, base editing)" },
        { v: "rna_therapeutics", label: "RNA therapeutics (mRNA, siRNA, antisense, LNP)" },
        { v: "peptide", label: "Peptides (GLP-1, macrocycles)" },
        { v: "vaccine", label: "Vaccines" },
        { v: "radiopharmaceutical", label: "Radiopharmaceuticals (radioligand therapy, theranostics)" },
        { v: "plasma_derived", label: "Plasma-derived / blood products" },
        { v: "microbiome", label: "Microbiome" },
        { v: "drug_device", label: "Drug-device combination" },
        { v: "medical_device", label: "Medical devices (medtech)" },
        { v: "generics_biosimilars", label: "Generics / biosimilars" },
        { v: "diagnostics", label: "Diagnostics" },
        { v: "__none__", none: true, label: "None of these" }
      ] }
  ],
  flags: [
    { id: "posting_gone", key: "x", label: "Posting gone (link dead or job taken down): the questions become optional" },
    { id: "seen_machine_label", key: "c", label: "I had already seen the tagger's labels for this posting" }
  ]
};
