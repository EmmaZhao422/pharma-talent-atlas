# Seed ontology for pharma R&D job text (v0.1)

Purpose: turn posting text into tags that a scientist would accept. This is a seed written from domain knowledge, **not yet validated against data**. Every pattern needs a precision/recall check on a hand-labelled sample (target: 300 postings, two annotators, report Cohen's kappa) before any trend built on it is published.

Conventions: patterns are case-insensitive Python `re` unless marked `(?-i:…)` for case-sensitive acronyms; `\b` word boundaries are implied around acronyms. Tag at three levels: title, "requirements/qualifications" section, and full text, because a modality named in the company boilerplate is not a requirement of the role. Store the matched span and section with every tag.

## 1. Modalities

| ID | Label | Synonyms / regex hints | Traps |
|---|---|---|---|
| MOD.SM | Small molecule | `small[- ]molecule`, `medicinal chemist`, `NCE\b`, `oral solid dos` | "small molecule" also appears in analytical/QC roles (that is fine, tag function separately). |
| MOD.TPD | Targeted protein degradation | `PROTACs?`, `degrader`, `molecular glue`, `targeted protein degradation`, `\bTPD\b`, `CRBN|cereblon|VHL ligand` | "TPD" is rare enough to need context. |
| MOD.COV | Covalent / chemoproteomics | `covalent inhibitor`, `chemoproteomic`, `\bABPP\b` | |
| MOD.PEP | Peptides incl. incretins | `peptide (therapeutic|drug|synthesis|chemist)`, `\bSPPS\b`, `GLP-?1`, `GIP\b`, `incretin`, `amylin`, `macrocycl` | "peptide mapping" is an analytical technique (TEC.MS), not a modality. |
| MOD.MAB | Monoclonal antibody | `monoclonal`, `\bmAbs?\b`, `antibody (discovery|engineering|therapeutic)` | Antibodies as reagents (IHC, ELISA) are everywhere: require "therapeutic", "engineering", "discovery" or CMC context. |
| MOD.BSAB | Bi-/multispecific, T-cell engagers | `bi-?specific`, `multi-?specific`, `T[- ]cell engager`, `\bTCE\b`, `\bBiTE\b` | |
| MOD.ADC | Antibody-drug conjugate | `antibody[- ]drug conjugate`, `(?-i:\bADCs?\b)`, `payload[- ]linker|linker[- ]payload`, `bioconjugat`, `\bDAR\b` | "ADC" = analog-to-digital converter in engineering/IT roles: require a pharma co-term (conjugate, payload, linker, oncology). |
| MOD.RLT | Radioligand / radiopharmaceutical | `radioligand`, `radiopharmaceutical`, `radioconjugate`, `theranostic`, `\bRLT\b`, `177Lu|lutetium`, `225Ac|actinium`, `radiochem`, `\bPSMA\b` | "radiolabel" for ADME studies is a technique, not this modality. |
| MOD.CART | CAR-T | `CAR[- ]?T\b`, `chimeric antigen receptor`, `allogeneic|autologous cell therap` | |
| MOD.INVIVOCAR | In vivo cell engineering | `in vivo CAR`, `in vivo (cell )?(engineering|reprogramming)`, `targeted LNP`, `lentiviral .* in vivo` | New and sparse: collect raw phrases first. |
| MOD.TCR | TCR-T / TCR therapeutics | `TCR[- ]?T\b`, `T[- ]cell receptor (therap|engineer)`, `\bTIL\b`, `tumou?r[- ]infiltrating lymphocyte` | "TCR sequencing" is a technique. |
| MOD.CELL.OTHER | Other cell therapy | `\bNK cell`, `CAR[- ]?NK`, `\biPSC`, `induced pluripotent`, `stem cell therap`, `Treg therap` | |
| MOD.GTX.AAV | Viral gene therapy | `\bAAV\b`, `adeno[- ]associated`, `lentivir`, `gene therapy`, `capsid (engineering|design)`, `vector (core|production)` | |
| MOD.EDIT | Gene editing | `gene edit`, `genome edit`, `CRISPR.*(therap|medicine)`, `base edit`, `prime edit`, `\bCas(9|12)\b` | CRISPR as a screening tool belongs to TEC.CRISPRSCREEN: split on "screen", "library", "knockout pool". |
| MOD.OLIGO | siRNA / ASO | `siRNA`, `\bASOs?\b`, `antisense`, `oligonucleotide`, `RNAi\b`, `GalNAc` | "ASO" also = administrative services only (benefits). Require nucleic-acid context. |
| MOD.MRNA | mRNA / LNP | `\bmRNA\b`, `messenger RNA`, `lipid nanoparticle`, `\bLNPs?\b`, `in vitro transcription|\bIVT\b`, `self[- ]amplifying|saRNA`, `circRNA|circular RNA` | "mRNA expression" as a readout: require therapeutic/vaccine/LNP context. |
| MOD.VAX | Vaccines | `vaccin`, `adjuvant`, `immunogen` | |
| MOD.PROT | Other recombinant proteins | `fusion protein`, `Fc[- ]fusion`, `enzyme replacement`, `recombinant protein therap`, `plasma[- ]derived`, `immunoglobulin (therapy|product)` | Plasma collection roles at CSL/Grifols are a different thing: tag FUN.PLASMA. |
| MOD.MICROB | Microbiome / phage / LBP | `microbiome`, `live biotherapeutic`, `phage` | |
| MOD.DTX | Digital therapeutics / devices | `digital therapeutic`, `\bSaMD\b`, `combination product`, `auto-?injector`, `drug[- ]device` | |

## 2. Techniques and skills

| ID | Label | Synonyms / regex hints | Traps |
|---|---|---|---|
| TEC.MS | LC-MS and mass spectrometry | `LC[-/ ]?MS(/MS)?`, `mass spectrometr`, `HRMS`, `Orbitrap`, `triple quad|QqQ`, `peptide mapping`, `intact mass`, `proteomics` | "MS" alone = Master of Science. Never match bare `MS`. |
| TEC.CHROM | Chromatography | `\bU?HPLC\b`, `\bSEC\b`, `\bGC\b(?=.*chromatograph)`, `ion exchange`, `Empower` | "SEC" = Securities and Exchange Commission in finance roles. |
| TEC.FLOW | Flow cytometry | `flow cytometry`, `\bFACS\b`, `spectral flow`, `CyTOF|mass cytometry`, `FlowJo` | |
| TEC.SC | Single-cell omics | `single[- ]cell`, `scRNA-?seq`, `snRNA-?seq`, `CITE-?seq`, `10x Genomics`, `spatial transcriptomics`, `Visium|Xenium|MERFISH` | |
| TEC.NGS | Sequencing / genomics | `\bNGS\b`, `next[- ]generation sequencing`, `RNA-?seq`, `WGS|WES`, `ATAC-?seq`, `long[- ]read` | |
| TEC.CRISPRSCREEN | Functional genomics screens | `CRISPR (screen|library|knock-?out|KO|interference|activation)`, `CRISPRi|CRISPRa`, `pooled screen`, `Perturb-?seq`, `functional genomics` | |
| TEC.IMG | Imaging / pathology | `high[- ]content (imaging|screening)`, `confocal`, `\bIHC\b`, `immunohistochem`, `multiplex immunofluorescence`, `digital pathology`, `cryo-?EM`, `in situ hybridi[sz]ation` | |
| TEC.STRUCT | Structural biology / biophysics | `crystallograph`, `cryo-?EM`, `\bSPR\b`, `Biacore`, `\bBLI\b`, `\bNMR\b`, `\bDSF\b`, `HDX` | "SPR" needs biophysics context. |
| TEC.ASSAY | Assay development / screening | `assay development`, `\bHTS\b`, `high[- ]throughput screen`, `ELISA`, `\bMSD\b`, `cell[- ]based assay`, `potency assay`, `ligand[- ]binding assay|\bLBA\b` | "MSD" is also Merck's name outside North America. |
| TEC.INVIVO | In vivo pharmacology | `in vivo pharmacolog`, `animal model`, `\bPDX\b`, `xenograft`, `syngeneic`, `rodent surgery`, `\bIACUC\b` | |
| TEC.DMPK | DMPK / ADME | `\bDMPK\b`, `\bADME\b`, `biotransformation`, `metabolite identification|MetID`, `in vitro pharmacokinetic`, `bioanalytic` | |
| TEC.PKPD | PK/PD and pharmacometrics | `PK/?PD`, `pharmacometric`, `population PK|popPK`, `NONMEM`, `Monolix`, `\bPBPK\b`, `\bQSP\b`, `quantitative systems pharmacology`, `model[- ]informed drug development|\bMIDD\b`, `\bTMDD\b`, `exposure[- ]response` | |
| TEC.TOX | Toxicology / safety | `toxicolog`, `nonclinical safety`, `GLP (stud|tox)`, `safety pharmacology`, `\bDART\b` | "GLP" (Good Laboratory Practice) vs "GLP-1": match `GLP-?1` first. |
| TEC.BIOSTAT | Biostatistics | `biostatistic`, `statistical analysis plan|\bSAP\b`, `adaptive design`, `Bayesian`, `estimand`, `survival analysis`, `\bSAS\b(?=.*(program|statistic))` | "SAP" is also the ERP vendor: require statistics context. |
| TEC.STATPROG | Statistical programming | `statistical programm`, `\bCDISC\b`, `\bSDTM\b`, `\bADaM\b`, `\bTLFs?\b`, `R Shiny` | |
| TEC.RWE | Real-world evidence / epidemiology | `real[- ]world (evidence|data)`, `\bRWE\b|\bRWD\b`, `\bHEOR\b`, `pharmacoepidemiolog`, `claims data`, `\bEHR\b`, `OMOP|OHDSI`, `target trial emulation` | |
| TEC.AIML | Machine learning / AI | `machine learning`, `deep learning`, `\bML\b`, `artificial intelligence`, `\bAI\b`, `neural network`, `PyTorch|TensorFlow|JAX`, `foundation model`, `large language model|\bLLMs?\b`, `generative AI|GenAI`, `agentic|AI agents?`, `\bMLOps\b` | "AI" as boilerplate ("we may use AI in hiring"): require it in responsibilities or requirements. "ML" also = millilitre: case-sensitive `(?-i:\bML\b)`. |
| TEC.AIDD | AI for drug discovery | `protein language model`, `AlphaFold`, `diffusion model`, `generative (chemistry|design)`, `de novo (protein|antibody) design`, `cheminformatic`, `\bQSAR\b`, `molecular dynamics`, `free energy perturbation|\bFEP\b`, `docking`, `computational chemist`, `virtual screening` | |
| TEC.COMPBIO | Computational biology / bioinformatics | `bioinformatic`, `computational biolog`, `multi-?omics`, `Bioconductor`, `Nextflow|Snakemake`, `statistical genetics`, `\bGWAS\b`, `Mendelian randomi[sz]ation`, `UK Biobank` | |
| TEC.DATAENG | Data engineering / platforms | `data engineer`, `ETL|ELT`, `Snowflake|Databricks|Spark|Airflow|dbt`, `knowledge graph`, `\bFAIR data\b`, `\bLIMS\b|\bELN\b` | |
| TEC.CMC | CMC development | `\bCMC\b`, `process development`, `drug substance|drug product`, `formulation (development|scientist)`, `analytical development`, `tech(nology)? transfer`, `scale[- ]up`, `\bQbD\b`, `\bPAT\b`, `\bMSAT\b` | "CMC" appears in regulatory roles too ("CMC regulatory"): tag both. |
| TEC.BIOPROC | Bioprocess | `upstream|downstream (process|development)`, `cell culture`, `bioreactor`, `perfusion`, `chromatography resin`, `\bTFF\b`, `viral clearance`, `fill[/ -]finish`, `lyophili[sz]`, `aseptic` | |
| TEC.GXP | GMP / quality systems | `\bc?GMP\b`, `\bGxP\b`, `\bGLP\b(?!-?1)`, `\bGCP\b`, `\bCAPA\b`, `deviation`, `batch record`, `validation (engineer|specialist)|\bCSV\b`, `data integrity`, `ALCOA`, `21 CFR Part 11`, `Annex 1` | "CSV" = comma-separated values in data roles. |
| TEC.AUTO | Lab automation | `lab(oratory)? automation`, `liquid handl`, `Hamilton|Tecan|Echo`, `robotic`, `self[- ]driving lab` | |
| TEC.CLINOPS | Clinical operations methods | `clinical trial (manager|associate)`, `\bCRA\b`, `site monitoring`, `\bTMF\b`, `decentrali[sz]ed trial|\bDCT\b`, `\bEDC\b`, `Medidata|Veeva`, `risk[- ]based monitoring` | |
| TEC.BIOMARK | Translational / biomarkers | `biomarker`, `translational (medicine|science)`, `companion diagnostic|\bCDx\b`, `patient stratification`, `ctDNA|liquid biopsy` | |

## 3. Therapeutic areas

| ID | Label | Hints |
|---|---|---|
| TA.ONC | Oncology / haematology | `oncolog`, `tumou?r`, `immuno-?oncology|\bI-?O\b`, `hematolog|haematolog`, `leuk(a)?emia|lymphoma|myeloma`, `solid tumou?r` |
| TA.IMM | Immunology / inflammation | `immunolog`, `autoimmun`, `inflammat`, `\bI&I\b`, `rheumat`, `dermatolog`, `\bIBD\b`, `atopic`, `lupus|\bSLE\b`, `immune reset` |
| TA.CVRM | Cardiovascular, renal, metabolic | `cardiovascular`, `cardiometabolic|\bCVRM\b|\bCVM\b`, `obesity`, `diabet`, `\bMASH\b|\bNASH\b`, `\bCKD\b|renal|nephrolog`, `heart failure`, `lipid` |
| TA.NEURO | Neuroscience / psychiatry | `neuroscien`, `neurolog`, `neurodegenerat`, `Alzheimer`, `Parkinson`, `psychiatr`, `\bCNS\b`, `migraine|pain`, `\bALS\b`, `epilep` |
| TA.RARE | Rare / genetic disease | `rare disease`, `orphan`, `genetic disease`, `lysosomal`, `h(a)?emophilia`, `cystic fibrosis`, `sickle cell` |
| TA.ID | Infectious disease / vaccines | `infectious disease`, `virolog`, `antiviral`, `\bHIV\b`, `hepatitis`, `antimicrobial|\bAMR\b`, `\bRSV\b` |
| TA.RESP | Respiratory | `respiratory`, `pulmon`, `asthma`, `\bCOPD\b`, `\bIPF\b` |
| TA.OPH | Ophthalmology | `ophthalm`, `retina`, `\bAMD\b` (trap: the chip maker) |
| TA.WH | Women's health / reproductive | `women'?s health`, `fertility`, `endometriosis`, `contracept` |
| TA.GI | Gastroenterology / hepatology | `gastroenterolog`, `hepatolog`, `\bGI\b` |
| TA.AESTH | Aesthetics | `aesthetic`, `neurotoxin`, `filler` |
| TA.AH | Animal health | `animal health`, `veterinar` (trap: veterinary pathologists in human safety assessment) |

## 4. Function families

| ID | Label | Title/keyword hints | Notes from the probes |
|---|---|---|---|
| FUN.RES | Research / discovery | `research`, `discovery`, `scientist`, `investigator`, `biology|chemistry|pharmacology` | Vertex's own Workday facet has a "Research" job category; prefer employer facets where they exist. |
| FUN.PRECLIN | Nonclinical development | `DMPK`, `toxicology`, `nonclinical`, `bioanalytical`, `pathology` | |
| FUN.CLINDEV | Clinical development | `clinical (development|science|scientist|research physician)`, `medical director`, `clinical pharmacology`, `clinical operations`, `biostat`, `data management` | "Clinical scientist" in clinical development vs "scientist" at the bench: do not merge. |
| FUN.REG | Regulatory affairs | `regulatory (affairs|strategy|CMC|operations)`, `labell?ing` | |
| FUN.SAFETY | Pharmacovigilance / drug safety | `pharmacovigilance|\bPV\b`, `drug safety`, `safety scientist|safety physician`, `patient safety` | "Safety scientist" here is not lab safety (EHS). |
| FUN.CMC | CMC / technical development | `process development`, `analytical development`, `formulation`, `MSAT`, `tech transfer` | |
| FUN.MFG | Manufacturing / supply chain / engineering | `manufactur`, `production (operator|technician)`, `supply chain`, `maintenance`, `process engineer`, `packaging`, `warehouse` | Large share of volume at Lilly, Novo, AbbVie; mostly not PhD-level. |
| FUN.QUAL | Quality (QA/QC) | `quality (assurance|control)|\bQA\b|\bQC\b`, `validation`, `compliance` | |
| FUN.MED | Medical affairs | `medical affairs`, `medical science liaison|\bMSL\b`, `medical information`, `HEOR`, `publications` | |
| FUN.COMM | Commercial / market access | `sales (rep|representative)`, `account (manager|director)`, `marketing|brand`, `market access`, `pricing`, `key account` | |
| FUN.DATA | Data science / AI / digital / IT | `data scien`, `machine learning`, `software engineer`, `informatics`, `\bIT\b`, `cyber`, `product owner`, `SAP` | Split R&D data science (TEC.AIDD, TEC.COMPBIO) from enterprise IT. |
| FUN.BD | Business development / strategy / portfolio | `business development`, `licensing`, `search and evaluation|S&E`, `portfolio`, `alliance management`, `corporate strategy` | |
| FUN.GA | G&A | `finance|accounting|\bFP&A\b`, `legal|counsel`, `human resources|\bHRBP\b|talent acquisition`, `procurement`, `facilities`, `communications` | |
| FUN.EARLY | Internships / early careers / postdocs | `intern(ship)?`, `co-?op`, `apprentice|Ausbildung|Duales Studium`, `graduate program`, `postdoc` | Seasonal: US summer-intern postings cluster in autumn (visible in the December probes). Report separately. |
| FUN.PLASMA | Plasma-centre operations | `plasma center`, `phlebotom`, `donor`, `\bLPN\b|\bEMT\b` | Dominates Grifols and CSL counts; exclude from R&D analyses. |

## 5. Seniority ladder

Titles differ by company; map to a common ordinal and keep the raw title. Where the employer exposes a grade (AbbVie's "Posting Grade"/"Workday Global Grade" custom fields, values such as 07 and 21 in the fixtures), store it: within one company it is a better ordinal than any title regex.

| Level | Scientific track | Management track | Regex hints |
|---|---|---|---|
| L0 | Intern, co-op, apprentice | | `intern|co-?op|apprentice|trainee|working student|Werkstudent` |
| L1 | Research Associate I/II, Technician, Associate Scientist | Coordinator, Analyst | `research associate|\bRA\b|technician|associate scientist|lab scientist|analyst` |
| L2 | Senior Research Associate, Scientist I | Specialist, Senior Analyst | `(senior|sr\.?) research associate|scientist I\b|specialist` |
| L3 | Scientist II, Scientist, Research Scientist; Postdoctoral Fellow (separate flag) | Manager | `scientist( II)?\b|research scientist|investigator\b|postdoc|\bmanager\b` |
| L4 | Senior Scientist, Senior Research Scientist, Research Investigator (Incyte) | Senior Manager | `(senior|sr\.?) (research )?(scientist|investigator)|(senior|sr\.?) manager` |
| L5 | Principal Scientist, Staff Scientist, Senior Research Investigator | Associate Director | `principal (scientist|investigator|engineer)|staff scientist|associate director|\bAD\b` |
| L6 | Senior Principal Scientist, Research Fellow, Scientific Associate Director | Director | `(senior|sr\.?) principal|research fellow|\bfellow\b|(?<!associate )director` |
| L7 | Distinguished Scientist, Senior Fellow, Scientific Director | Senior Director | `distinguished|senior fellow|(senior|sr\.?) director` |
| L8 | | Executive Director, Vice President, Head of | `executive director|vice president|\bS?VP\b|\bhead of\b|global head|chief` |

Traps: "Investigator" is a bench rank at some firms (Incyte, Novartis) and a clinical-site role elsewhere; "Fellow" can mean postdoc or a very senior scientist; "Associate" before or after the noun changes the level ("Associate Scientist" L1 vs "Scientist Associate Director" L5-6); combined titles ("Scientist I/II", "Senior Scientist/Associate Director", "Research/Sr. Research Investigator") should be stored as a level range; gender markers "(m/f/d)", "(M/F)", "(H/F)", "(all genders)" must be stripped before matching; German/French/Japanese/Chinese titles need their own lists (the SuccessFactors sites post in local languages).

Useful extra fields to parse: degree requirement (`Ph\.?D|doctorate|M\.?D\.?|PharmD|DVM|Master|Bachelor|B\.?S\.?`), years of experience (`(\d+)\+? years`), work model (`remote|hybrid|on-?site`), pay range (JSON-LD `baseSalary`, SmartRecruiters `compensation`), contract type (`fixed[- ]term|temporary|contractor|befristet`), language of the posting.

## 6. How to validate before trusting any chart

1. Sample 300 postings stratified by company and function; two annotators tag modality, technique, function and level from the full text; report agreement.
2. Score the regex layer against that set per tag; drop or rewrite tags below 0.9 precision. Then test whether an embedding or LLM classifier beats it, following the validation design in Hansen et al. (NBER WP 31007).
3. Section-aware matching: a tag in company boilerplate counts for nothing; a tag in the title counts most.
4. Freeze the ontology version with each data release; when a tag changes, re-tag history and publish both series.
5. Sanity anchors: a company with marketed products in a modality (Novartis radioligands, Daiichi Sankyo and AstraZeneca ADCs, Lilly and Novo incretins) should show that modality in its postings. If it does not, the tagger or the coverage is wrong.
