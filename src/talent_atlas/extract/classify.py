"""Function-family and seniority classification.

Two layers:

1. **Rules** on the title (ordered regexes; first match wins), with the ATS department as a
   tie-breaker. Transparent, auditable, and the source of *silver* labels.
2. **Model**: TF-IDF + multinomial logistic regression trained on the silver labels using
   the description text (and title n-grams), applied only where the rules abstain. It is
   evaluated with company-grouped cross-validation (no company appears in both train and
   test) so the score reflects transfer to an unseen employer, and against a small
   hand-labelled gold set of titles (``resources/gold_titles.jsonl``).

Silver-label caveat: the model can at best reproduce the rules' notion of each class; its
cross-validated score measures agreement with the rules, not ground truth. Only the gold
set measures accuracy.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from importlib import resources
from typing import Any

import numpy as np

FUNCTIONS = (
    "research", "clinical_development", "cmc_manufacturing", "quality", "regulatory",
    "medical_affairs", "safety_pv", "data_computational", "commercial", "engineering_it",
    "corporate", "other",
)
SENIORITY = (
    "intern", "postdoc", "entry", "mid", "senior", "principal", "manager", "director",
    "executive", "unknown",
)


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


# Ordered: first match wins. Specific functions come before generic "scientist/engineer".
_FUNCTION_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("safety_pv", _rx(r"pharmacovigilance|drug safety|patient safety|global safety|safety (?:scientist|physician|surveillance|operations|risk|lead)|case (?:intake|processing)|\bQPPV\b|\bPV\b")),
    # unambiguous field-commercial titles first: they often contain a therapeutic area
    # ("Immunology Therapeutic Specialist") that would otherwise read as research
    ("commercial", _rx(r"\bsales\b|account (?:manager|executive|director|specialist)|territory|therapeutic specialist|(?:sales|specialty|medical|oncology) representative|reimbursement|market access|key account")),
    ("regulatory", _rx(r"regulatory|\bCMC reg|\bRA (?:specialist|manager|associate)|labell?ing (?:specialist|manager|lead)")),
    ("medical_affairs", _rx(r"medical (?:science|scientific) liaison|\bMSL\b|medical affairs|medical (?:advisor|adviser|director|manager|information|info\w*|lead|communications|education|writer|writing|liaison)|field medical|scientific communications|publications?\b")),
    ("quality", _rx(r"quality|\bQA\b|\bQC\b|\bGMP auditor|compliance (?:specialist|auditor)|validation|\bCSV\b|qualified person|\bCQV\b|microbiolog(?:y|ist) (?:analyst|technician)")),
    ("data_computational", _rx(r"biostatisti|statistic(?:ian|al)|data scien|machine learning|\bAI\b|artificial intelligence|bioinformatic|computational|cheminformatic|pharmacometri|epidemiolog|real[- ]world|\bRWE\b|\bHEOR\b|health economics|data (?:engineer|analyst|analytics|manager|management|steward|architect)|statistical programm|analytics")),
    ("clinical_development", _rx(r"clinical|\bCRA\b|\bCTA\b|\btrials?\b|study (?:manager|start|lead|director|physician|delivery)|site (?:manager|management|monitor)|medical monitor|translational medicine|clinical pharmacolog|protocol|patient recruitment")),
    ("cmc_manufacturing", _rx(r"manufactur|production|process (?:development|engineer|scientist|technician|operator|expert|chemist|specialist)|bioprocess|upstream|downstream|fill[- ]?finish|packag|formulation|drug (?:product|substance)|\bCMC\b|\bMSAT\b|tech(?:nology|nical)? transfer|supply chain|logistics|warehouse|storeroom|inventory|replenishment|demand (?:planner|planning|&)|planner|planning|procurement|sourcing|maintenance|operator|technician|\btech\b|plant|facilit|\bEHS\b|environment(?:al)?(?:,? health| specialist| engineer)|hygienist|continuous improvement|\blean\b|utilities|automation|mechanic|electrician|calibration|metrology|pilot (?:plant|scientist)|materials? (?:handler|management)|aseptic|sterile|device (?:engineer|development)|buyer|operations (?:manager|lead|supervisor|specialist|associate)|production")),
    ("research", _rx(r"scientist|research(?:er)?\b|\bR&D\b|discovery|biolog|chemist|pharmacolog|toxicolog|\bDMPK\b|bioanaly|immunolog|oncology research|post-?doc|laborator|\blab\b|in[- ]vivo|in[- ]vitro|assay|antibody|protein|genomic|molecular|preclinical|non-?clinical|translational|biomarker|veterinar|pathologist|histolog|analytical|fellow")),
    ("commercial", _rx(r"sales|account (?:manager|executive|director|specialist)|territory|marketing|brand|market access|commercial|business development|key account|product manager|customer|pricing|reimbursement|payer|launch|representative|\brep\b|field (?:access|reimbursement)|trade|omnichannel|patient (?:services|support|access)|specialty (?:representative|consultant)|district manager|regional (?:business|sales)|consultant,? (?:oncology|immunology|neuroscience|dermatology)")),
    ("engineering_it", _rx(r"software|developer|devops|\bIT\b|information technology|cyber|security (?:engineer|analyst|architect)|cloud|infrastructure|\bSAP\b|systems? (?:engineer|analyst|administrator|architect)|solution architect|full[- ]stack|front[- ]?end|back[- ]?end|network engineer|digital (?:product|platform)|product owner|scrum|\bERP\b|platform engineer|engineer")),
    ("corporate", _rx(r"financ|account(?:ant|ing)|controller|\bFP&A\b|treasury|\btax\b|audit|human resources|\bHR\b|talent|recruit|people (?:partner|operations)|legal|counsel|attorney|paralegal|patent|compliance|communications|public affairs|government affairs|policy|administrative|executive assistant|office manager|strategy|project manag|program manag|\bPMO\b|portfolio|learning|training|payroll|security|corporate|investor|sustainability|procurement|receptionist|assistant|business (?:analyst|partner|operations|excellence)|change management|alliance")),
]

_SENIORITY_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("intern", _rx(r"\bintern(?:ship)?\b|co-?op\b|summer student|working student|werkstudent|apprentice|trainee|stagiaire|praktik|graduate program|\bstudent\b|industrial placement")),
    ("postdoc", _rx(r"post-?doc(?:toral)?")),
    ("executive", _rx(r"\b(?:S|E)?VP\b|vice president|chief \w+ officer|\bC[EFOMST]O\b|president")),
    ("director", _rx(r"director|\bdir\b")),
    ("executive", _rx(r"head of|global head|general manager")),
    ("principal", _rx(r"principal|\bstaff\b|distinguished|fellow\b|expert\b")),
    # field roles titled "manager" that are individual contributors
    ("mid", _rx(r"territory (?:business |sales |account )?manager|field reimbursement manager")),
    ("manager", _rx(r"manager|\bmgr\b|supervisor|team ?lead(?:er)?|group lead(?:er)?|\blead\b")),
    ("senior", _rx(r"\bsenior\b|\bsr\.?\b|\bIII\b|\bIV\b|\b[34]\b$")),
    ("entry", _rx(r"\bassociate\b|\bassistant\b|\bjunior\b|\bjr\.?\b|\bI\b|\b1\b$|entry[- ]level|technician|\btech\b|operator|graduate|coordinator|clerk|inspector")),
    ("mid", _rx(r"scientist|engineer|specialist|analyst|\bII\b|\b2\b$|representative|chemist|biologist|statistician|programmer|developer|liaison|consultant|advisor|counsel|partner|physician|nurse|pharmacist|accountant|planner|buyer|auditor|writer|designer|architect|administrator|officer|executive")),
]

_DEPARTMENT_HINTS: list[tuple[str, re.Pattern[str]]] = [
    ("research", _rx(r"research|discovery|r&d|science")),
    ("clinical_development", _rx(r"clinical|development")),
    ("cmc_manufacturing", _rx(r"manufactur|production|supply|operations|technical|engineering & skilled")),
    ("quality", _rx(r"quality")),
    ("regulatory", _rx(r"regulatory")),
    ("medical_affairs", _rx(r"medical")),
    ("commercial", _rx(r"sales|marketing|commercial|market access")),
    ("engineering_it", _rx(r"information technology|\bIT\b|digital|software")),
    ("corporate", _rx(r"finance|human resources|legal|communications|administration|procurement")),
]


@dataclass(frozen=True)
class RuleLabel:
    function: str
    function_source: str  # title_rule / department_rule / none
    seniority: str


def classify_function_rule(title: str, department: str | None = None) -> tuple[str, str]:
    for label, rx in _FUNCTION_RULES:
        if rx.search(title or ""):
            return label, "title_rule"
    if department:
        for label, rx in _DEPARTMENT_HINTS:
            if rx.search(department):
                return label, "department_rule"
    return "other", "none"


def classify_seniority(title: str) -> str:
    # "Associate Director" / "Senior Director" are directors; "Associate Scientist" is entry.
    for label, rx in _SENIORITY_RULES:
        if rx.search(title or ""):
            return label
    return "unknown"


def classify_rules(title: str, department: str | None = None) -> RuleLabel:
    function, source = classify_function_rule(title, department)
    return RuleLabel(function, source, classify_seniority(title))


# ---------------------------------------------------------------------- model
@dataclass
class FunctionModel:
    """TF-IDF + logistic regression over title and description text."""

    pipeline: Any
    classes: list[str]

    def predict(self, titles: list[str], texts: list[str]) -> tuple[list[str], np.ndarray]:
        docs = _docs(titles, texts)
        proba = self.pipeline.predict_proba(docs)
        idx = proba.argmax(axis=1)
        return [self.classes[i] for i in idx], proba.max(axis=1)


def _docs(titles: list[str], texts: list[str]) -> list[str]:
    # the title is repeated so that its tokens carry more weight than a single body mention
    return [f"{t} . {t} . {(x or '')[:4000]}" for t, x in zip(titles, texts, strict=True)]


def _make_pipeline() -> Any:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    return make_pipeline(
        TfidfVectorizer(
            lowercase=True, ngram_range=(1, 2), min_df=2, max_df=0.9, sublinear_tf=True,
            max_features=30000, token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z&+/-]{1,}\b",
        ),
        LogisticRegression(C=5.0, max_iter=300, tol=1e-3, class_weight="balanced"),
    )


def train_function_model(
    titles: list[str], texts: list[str], labels: list[str]
) -> FunctionModel | None:
    """Fit on silver labels. Returns ``None`` if there is too little data to learn from."""
    classes = sorted(set(labels))
    if len(labels) < 50 or len(classes) < 3:
        return None
    pipe = _make_pipeline()
    pipe.fit(_docs(titles, texts), labels)
    return FunctionModel(pipe, list(pipe.classes_))


def cross_validate_function_model(
    titles: list[str], texts: list[str], labels: list[str], groups: list[str], n_splits: int = 5
) -> dict[str, Any]:
    """Company-grouped cross-validation against silver labels.

    Returns accuracy, macro-F1 and per-class precision/recall/F1/support. With fewer than
    ``n_splits`` distinct groups, falls back to stratified K-fold and says so (``cv``).
    """
    from sklearn.model_selection import GroupKFold, StratifiedKFold

    y = np.array(labels)
    docs = np.array(_docs(titles, texts), dtype=object)
    n_groups = len(set(groups))
    min_class = min(np.unique(y, return_counts=True)[1])
    if n_groups >= 3:
        k = min(n_splits, n_groups)
        splitter: Any = GroupKFold(n_splits=k)
        splits = list(splitter.split(docs, y, groups=np.array(groups)))
        cv = f"GroupKFold(k={k}) by company"
    elif min_class >= 2:
        k = int(min(n_splits, min_class))
        splits = list(StratifiedKFold(n_splits=k, shuffle=True, random_state=0).split(docs, y))
        cv = f"StratifiedKFold(k={k}) (too few companies for grouped CV: optimistic)"
    else:
        return {"cv": "skipped (a class has a single example)", "n": len(y)}
    pred = np.empty(len(y), dtype=object)
    for train, test in splits:
        if len(set(y[train])) < 2:
            pred[test] = y[train][0]
            continue
        pipe = _make_pipeline()
        pipe.fit(list(docs[train]), y[train])
        pred[test] = pipe.predict(list(docs[test]))
    return {"cv": cv, "n": len(y), **score_predictions(list(y), list(pred))}


def score_predictions(gold: list[str], pred: list[str]) -> dict[str, Any]:
    """Accuracy, macro-F1 and a per-class report (plain dicts, JSON-serialisable)."""
    from sklearn.metrics import accuracy_score, precision_recall_fscore_support

    labels = sorted(set(gold) | set(pred))
    p, r, f, s = precision_recall_fscore_support(gold, pred, labels=labels, zero_division=0)
    present = [i for i, lab in enumerate(labels) if lab in set(gold)]
    return {
        "accuracy": round(float(accuracy_score(gold, pred)), 4),
        "macro_f1": round(float(np.mean([f[i] for i in present])), 4) if present else None,
        "per_class": {
            lab: {
                "precision": round(float(p[i]), 3), "recall": round(float(r[i]), 3),
                "f1": round(float(f[i]), 3), "support": int(s[i]),
            }
            for i, lab in enumerate(labels)
        },
    }


def load_gold_titles() -> list[dict[str, Any]]:
    """Hand-labelled titles shipped with the package (see the file header for provenance)."""
    path = resources.files("talent_atlas.resources").joinpath("gold_titles.jsonl")
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            rows.append(json.loads(line))
    return rows


def evaluate_rules_on_gold(gold: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Score the title rules against the gold set (function and seniority separately)."""
    gold = load_gold_titles() if gold is None else gold
    if not gold:
        return {"n": 0}
    preds = [classify_rules(g["title"], g.get("department")) for g in gold]
    out: dict[str, Any] = {"n": len(gold)}
    out["function"] = score_predictions([g["function"] for g in gold], [p.function for p in preds])
    sen = [(g["seniority"], p.seniority) for g, p in zip(gold, preds, strict=True) if g.get("seniority")]
    if sen:
        out["seniority"] = score_predictions([a for a, _ in sen], [b for _, b in sen])
    return out
