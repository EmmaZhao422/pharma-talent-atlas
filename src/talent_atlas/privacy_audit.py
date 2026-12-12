"""Personal-data and secret audit for everything this project commits or publishes.

The crawler's promise is "no personal data, no third-party tokens". A promise that is not
checked decays, so this module scans files (JSON, JSON lines, gzip, CSV, Parquet, HTML, XML,
YAML, Markdown, plain text) for

* e-mail addresses (other than an explicit allow-list of placeholders);
* phone numbers (international and national formats, label-led forms);
* person fields in structured payloads (``recruiter``, ``hiringManager``, ``creator``,
  ``contactName``, ``firstName`` ... with a non-redacted value);
* contact-name phrases in free text ("Recruiter: Jane Doe", "please contact Dr. Smith");
* employee / worker identifiers;
* third-party credentials (cloud keys, JWTs, bearer tokens, ``api_key = "..."``).

It is deliberately biased towards false positives: a hit fails CI, and a human either
removes the data or adds a narrowly scoped, commented entry to ``ALLOW`` below.

This is a *regex* audit. It cannot recognise a bare name in running prose ("Jane leads the
team"); see docs/legal_ethics.md for that residual risk and why description text is not
published at all.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# --------------------------------------------------------------------------- patterns
EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
# obfuscated forms: "jane.doe (at) example.com", "jane dot doe at example dot com"
EMAIL_OBFUSCATED_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]{2,}\s*(?:\(at\)|\[at\]|\{at\}|\s+at\s+)\s*[A-Za-z0-9-]{2,}"
    r"\s*(?:\(dot\)|\[dot\]|\s+dot\s+)\s*[A-Za-z]{2,}\b",
    re.I,
)
_PHONE_INTL_RE = re.compile(r"(?<![\w+])(?:\+|00)[1-9]\d{0,2}[\s().\-/]{0,3}(?:\(0\)[\s.\-]?)?\d(?:[\s().\-/]{0,2}\d){6,13}(?!\d)")
_PHONE_NANP_RE = re.compile(r"(?<![\w$€£.,\-/])\(?\b[2-9]\d{2}\)?[\s.\-]\d{3}[\s.\-]\d{4}\b(?![\-/.]?\d)")
_PHONE_LABEL_RE = re.compile(
    r"(?i)\b(?:tel(?:ephone|efon|\.)?|phone|fon|mobile|mobil|handy|cell|fax|call(?: us)?(?: at| on)?|whatsapp)"
    r"\s*(?:no\.?|number|nr\.?|nummer)?\s*[:.]?\s*(\(?\+?\d[\d\s().\-/]{6,18}\d)"
)
_PHONE_TRUNK_RE = re.compile(r"(?<![\w$€£.,\-/+])0\d{2,4}[\s\-]\d{3,4}(?:[\s\-]?\d{3,4}){1,2}(?![\-/.,]?\d)")
PHONE_RES = (_PHONE_INTL_RE, _PHONE_NANP_RE, _PHONE_LABEL_RE, _PHONE_TRUNK_RE)

_NAME = r"(?:[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’]+|[A-Z]\.)(?:[ \-][A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’]+){1,3}"
_ROLE_LABELS = (
    r"recruiter|sourcer|hiring manager|hiring lead|talent (?:acquisition )?(?:partner|specialist|advisor|"
    r"manager|lead)|contact person|your contact|contact|point of contact|ansprechpartner(?:in)?|"
    r"ansprechperson|kontakt(?:person)?|personne à contacter|contacto|persona de contacto|"
    r"contactpersoon|kontaktperson|referente|担当者?|联系人|聯絡人"
)
_HONORIFIC = r"(?:Mr|Ms|Mrs|Mx|Dr|Prof|Herr|Frau|Mme)\.?"
# "Recruiter: Jane Doe" (a colon is required: "Talent Acquisition Partner - Early Careers" is a
# job title, not a contact line).
CONTACT_LABEL_RE = re.compile(
    rf"(?i:\b(?:{_ROLE_LABELS}))\s*(?::|[\-–—]\s*(?={_HONORIFIC}\s))\s*(?:{_HONORIFIC}\s+)?({_NAME})"
)
_CONTACT_VERBS = (
    r"contact|reach out to|call|e-?mail|write to|ask for|get in touch with|speak (?:to|with)|"
    r"wenden Sie sich (?:bitte )?an|kontaktieren Sie|contactez|contacter|contacte a|contactar a|"
    r"contattare|kontakt(?:e|a)?|ta kontakt med|neem contact op met"
)
# Capitalised words that follow "contact ..." without being a person.
_NOT_A_NAME = (
    r"Human|Talent|Customer|People|Our|The|Your|Us|HR|IT|Global|Local|Corporate|Medical|Clinical|"
    r"Technical|Occupational|Employee|Recruiting|Recruitment|Support|Service|Services|Center|Centre|"
    r"Team|Department|Health|Safety|Quality|Regulatory|Compliance|Legal|Sales|Marketing|Novo|Sun|"
    r"Merck|Bristol|Eli|Johnson|Boehringer|Daiichi|Kyowa|Jazz|Bausch|Sanofi|Roche|Bayer|Takeda"
)
CONTACT_PHRASE_RE = re.compile(
    rf"\b(?:{_CONTACT_VERBS})\s+(?:(?:our|the|your|unseren?|unsere|notre)\s+)?"
    r"(?:(?:recruiter|hiring manager|colleague|talent acquisition partner)[,:]?\s+)?"
    rf"(?:{_HONORIFIC}\s+({_NAME}|[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+)|(?!(?:{_NOT_A_NAME})\b)({_NAME}))"
)
HONORIFIC_NAME_RE = re.compile(rf"\b(?:Mr|Ms|Mrs|Mx|Herr|Frau|Mme)\.?\s+({_NAME}|[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+)\b")
_URL_ONLY_RE = re.compile(r"^\s*https?://\S+\s*$")

# Keys of structured payloads that hold a person (or their contact details / identifier).
PERSON_KEY_RE = re.compile(
    r"(?i)^(?:"
    r"recruiters?|sourcers?|hiring_?(?:manager|lead|team)s?|creator|created_?by|updated_?by|modified_?by|"
    r"posted_?by|owner|job_?owner|req(?:uisition)?_?owner|assignee|author|"
    r"(?:recruiter|sourcer|hiring_?manager|manager|contact|owner|creator|user|person|employee|author|"
    r"approver|interviewer|referrer|coordinator)_?(?:name|full_?name|first_?name|last_?name|e?_?mail|phone|id|"
    r"number|title|photo|avatar|image|url|linkedin)|"
    r"first_?name|last_?name|full_?name|given_?name|family_?name|sur_?name|"
    r"e_?mail(?:_?address)?|phone(?:_?number)?|mobile(?:_?number)?|telephone|fax|"
    r"employee_?(?:id|number|no)|worker_?id|personnel_?(?:id|number)|badge_?(?:id|number)|user_?(?:id|name)|login|"
    r"linkedin(?:_?url)?|contact(?:_?person)?|contacts|point_?of_?contact|poc"
    r")$"
)
# Person keys embedded in non-JSON text (HTML data blobs, JS objects).
_INLINE_PERSON_KEY_RE = re.compile(
    r"""["'](recruiter(?:Name|Email|_name|_email)?|hiringManager(?:Name|Email)?|hiring_manager(?:_name|_email)?|"""
    r"""creator|createdBy|postedBy|contactName|contactEmail|contactPerson|contactPhone|ownerName|"""
    r"""employeeId|employee_id|workerId)["']\s*:\s*(?:\{[^{}]{0,300}\}|["']([^"']{2,120})["'])"""
)
EMPLOYEE_ID_RE = re.compile(r"(?i)\b(?:employee|worker|personnel|staff|badge)\s*(?:id|no\.?|number|#)\s*[:=#]?\s*([A-Z]{0,3}\d{4,10})\b")

# Values that count as "already redacted / not a person".
_REDACTED_RE = re.compile(
    r"(?i)^\s*(?:|\[?\s*(?:redacted[^\]]*|name removed|email removed|phone removed|removed|hidden|n/?a|none|null|"
    r"unknown|anonymous|system|admin|not (?:applicable|specified|disclosed))\s*\]?|x{3,}|\*{3,}|-+|0+)\s*$"
)

SECRET_RES: dict[str, re.Pattern[str]] = {
    "google_api_key": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "aws_access_key_id": re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA)[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    "slack_token": re.compile(r"\bxox[abeoprs]-[A-Za-z0-9-]{10,}\b"),
    "slack_webhook": re.compile(r"hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+"),
    "stripe_key": re.compile(r"\b(?:sk|rk)_(?:live|test)_[0-9A-Za-z]{16,}\b"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b"),
    "mapbox_token": re.compile(r"\b[ps]k\.eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,}\b"),
    "private_key_block": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY"),
    "sentry_dsn": re.compile(r"https://[0-9a-f]{32}(?::[0-9a-f]{32})?@[A-Za-z0-9.\-]+/\d+"),
    "azure_instrumentation_key": re.compile(r"(?i)instrumentationkey\W{1,4}[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"),
    "azure_storage_sas": re.compile(r"(?i)[?&]sig=[A-Za-z0-9%+/]{30,}"),
    "sendgrid_key": re.compile(r"\bSG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}\b"),
    "twilio_key": re.compile(r"\b(?:AC|SK)[0-9a-f]{32}\b"),
    "newrelic_key": re.compile(r"\b(?:NRAK-[A-Z0-9]{27}|NRJS-[0-9a-f]{19}|NRII-[A-Za-z0-9_\-]{32})\b"),
    "bearer_token": re.compile(r"(?i)\bbearer\s+[A-Za-z0-9_\-\.=+/]{24,}"),
    "basic_auth_url": re.compile(r"\b[a-z][a-z0-9+.\-]*://[^/\s:@\"'<>]{1,64}:[^/\s:@\"'<>]{3,64}@[A-Za-z0-9.\-]+"),
    "secret_assignment": re.compile(
        r"""(?ix)["']?\b(api[_\-]?key|apikey|x[_\-]api[_\-]key|client[_\-]?secret|app[_\-]?secret|secret[_\-]?key|
        access[_\-]?token|auth[_\-]?token|id[_\-]?token|refresh[_\-]?token|subscription[_\-]?key|
        license[_\-]?key|private[_\-]?key|csrf[_\-]?token|xsrf[_\-]?token|session[_\-]?(?:id|token)|
        password|passwd|authorization)\b["']?\s*[:=]\s*["']([A-Za-z0-9_\-\.=+/%]{16,})["']"""
    ),
}
_SECRET_PLACEHOLDER_RE = re.compile(r"(?i)redacted|removed|example|placeholder|your[_\-]?|x{6,}|\*{4,}|<[^>]+>|\$\{")

# --------------------------------------------------------------------------- allow-list
# Each entry: (kind, compiled regex on the matched value, reason). Keep this short.
ALLOW: list[tuple[str, re.Pattern[str], str]] = [
    ("email", re.compile(r"(?i)@users\.noreply\.github\.com$"), "GitHub no-reply commit address"),
    ("email", re.compile(r"(?i)^noreply@anthropic\.com$"), "co-author trailer convention"),
    ("email", re.compile(r"(?i)@(?:example\.(?:com|org|net)|example)$"), "RFC 2606 documentation domain"),
    ("email", re.compile(r"(?i)^\d+(?:\.\d+)*@\d+(?:\.\d+)*x$|@[0-9.]+x(?:\.\w+)?$"), "asset name like logo@2x.png"),
    ("contact_name", re.compile(r"^(?:Reddy|Reddy's|Reddys)\b"), "Dr. Reddy's is a company"),
]

# Text fields of structured rows in which a phone-like digit run is an identifier, not a phone.
_ID_LIKE_KEYS = re.compile(
    r"(?i)(?:^|_)(?:id|ids|hash|url|uri|href|token|key|req|requisition|ref|reference|number|code|sku|"
    r"date|time|timestamp|lastmod|posted|total|count|offset|size|bytes|lat|lng|lon|latitude|longitude|"
    r"accession|cik|ein|nct|ndc|doi|pmid|isbn|issn|version)(?:_|$)|(?:Id|Url|Hash|Number|Date|Code|Time|Ts)$"
)


@dataclass(frozen=True)
class Finding:
    path: str
    kind: str  # email / phone / person_field / contact_name / employee_id / secret:<name>
    where: str  # JSON path, CSV column or "line N"
    excerpt: str  # masked: enough to locate the hit, never the full value

    def __str__(self) -> str:
        return f"{self.path}: {self.kind} at {self.where}: {self.excerpt}"


def mask(value: str, keep: int = 3) -> str:
    """Mask a sensitive value for reports (the audit log must not itself leak the data)."""
    v = " ".join(str(value).split())
    if len(v) <= keep * 2:
        return v[:1] + "***"
    return f"{v[:keep]}***{v[-keep:]} ({len(v)} chars)"


def _allowed(kind: str, value: str) -> bool:
    return any(k == kind and rx.search(value) for k, rx, _ in ALLOW)


def scan_text(text: str, *, phones: bool = True, names: bool = True) -> Iterator[tuple[str, str]]:
    """Yield ``(kind, matched value)`` for every hit in a piece of free text."""
    for m in EMAIL_RE.finditer(text):
        if not _allowed("email", m.group(0)):
            yield "email", m.group(0)
    for m in EMAIL_OBFUSCATED_RE.finditer(text):
        yield "email", m.group(0)
    if _URL_ONLY_RE.match(text):  # path segments are not prose: "/Contact-Center-Lead/001/137755615"
        phones = names = False
    if phones:
        seen: set[tuple[int, int]] = set()
        for rx in PHONE_RES:
            for m in rx.finditer(text):
                span = m.span()
                if any(a <= span[0] < b or a < span[1] <= b for a, b in seen):
                    continue
                value = m.group(m.lastindex or 0)
                digits = re.sub(r"\D", "", value)
                if not 8 <= len(digits) <= 15 or len(set(digits)) <= 2:
                    continue
                if re.fullmatch(r"(?:19|20)\d{2}[\s.\-/]\d{2}[\s.\-/]\d{2}.*", value.strip()):
                    continue  # a date
                seen.add(span)
                yield "phone", value
    if names:
        for rx in (CONTACT_LABEL_RE, CONTACT_PHRASE_RE, HONORIFIC_NAME_RE):
            for m in rx.finditer(text):
                name = next((g for g in m.groups() if g), m.group(0))
                if not _allowed("contact_name", name):
                    yield "contact_name", m.group(0)
    for m in EMPLOYEE_ID_RE.finditer(text):
        yield "employee_id", m.group(0)
    for m in _INLINE_PERSON_KEY_RE.finditer(text):
        value = m.group(2)
        if value is None or not _REDACTED_RE.match(value):
            yield "person_field", m.group(0)[:80]
    yield from scan_secrets(text)


def scan_secrets(text: str) -> Iterator[tuple[str, str]]:
    for name, rx in SECRET_RES.items():
        for m in rx.finditer(text):
            value = m.group(m.lastindex or 0)
            if name in ("secret_assignment", "bearer_token") and _SECRET_PLACEHOLDER_RE.search(value):
                continue
            if name == "secret_assignment" and (len(set(value)) < 8 or (value.isalpha() and value.islower())):
                continue  # "password": "aaaaaaaaaaaaaaaa", prose words
            yield f"secret:{name}", value


def _person_value_is_set(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, int | float):
        return value != 0
    if isinstance(value, str):
        return not _REDACTED_RE.match(value)
    if isinstance(value, dict):
        return any(_person_value_is_set(v) for v in value.values())
    if isinstance(value, list):
        return any(_person_value_is_set(v) for v in value)
    return True


def scan_json(obj: Any, path: str = "$") -> Iterator[tuple[str, str, str]]:
    """Yield ``(kind, json path, value)`` for a parsed JSON document."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            here = f"{path}.{key}"
            k = str(key)
            if PERSON_KEY_RE.match(k) and _person_value_is_set(value):
                yield "person_field", here, json.dumps(value, ensure_ascii=False)[:120]
                continue  # the whole value is already reported
            if isinstance(value, str):
                id_like = bool(_ID_LIKE_KEYS.search(k))
                for kind, hit in scan_text(value, phones=not id_like):
                    yield kind, here, hit
                # JSON (or HTML with embedded JSON) inside a string value
                stripped = value.lstrip()
                if stripped[:1] in "{[" and len(stripped) < 2_000_000:
                    try:
                        inner = json.loads(stripped)
                    except ValueError:
                        inner = None
                    if inner is not None:
                        yield from scan_json(inner, here + "<json>")
            else:
                yield from scan_json(value, here)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            yield from scan_json(item, f"{path}[{i}]")
    elif isinstance(obj, str):
        for kind, hit in scan_text(obj):
            yield kind, path, hit


# --------------------------------------------------------------------------- files
_TEXT_SUFFIXES = {
    ".html", ".htm", ".xml", ".txt", ".md", ".yaml", ".yml", ".js", ".css", ".py", ".toml", ".cfg", ".sh",
    ".rss", ".svg", "",
}
_SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".ruff_cache", ".pytest_cache", ".mypy_cache"}


def _read_bytes(path: Path) -> bytes:
    data = path.read_bytes()
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def _scan_lines(text: str) -> Iterator[tuple[str, str, str]]:
    for no, line in enumerate(text.splitlines(), start=1):
        if len(line) > 200_000:  # minified blobs: scan in overlapping windows
            for start in range(0, len(line), 150_000):
                for kind, hit in scan_text(line[start : start + 160_000]):
                    yield kind, f"line {no}", hit
            continue
        for kind, hit in scan_text(line):
            yield kind, f"line {no}", hit


def _embedded_json(text: str) -> Iterator[Any]:
    """JSON documents embedded in HTML: ld+json / application/json scripts and data blobs."""
    for m in re.finditer(r"<script[^>]*type=[\"']application/(?:ld\+)?json[\"'][^>]*>(.*?)</script>", text, re.S | re.I):
        try:
            yield json.loads(m.group(1), strict=False)
        except ValueError:
            continue


def scan_file(path: Path, rel: str | None = None) -> list[Finding]:
    """Scan one file. Unknown binary formats are skipped (images, fonts, DuckDB files)."""
    rel = rel or str(path)
    name = path.name.lower()
    inner = name[:-3] if name.endswith(".gz") else name
    suffix = Path(inner).suffix
    out: list[Finding] = []

    def add(kind: str, where: str, value: str) -> None:
        out.append(Finding(rel, kind, where, mask(value)))

    if suffix == ".parquet":
        import pandas as pd

        df = pd.read_parquet(path)
        for col in df.columns:
            if PERSON_KEY_RE.match(str(col)) and df[col].notna().any():
                add("person_field", f"column {col}", str(df[col].dropna().iloc[0]))
            if df[col].dtype != object and str(df[col].dtype) not in ("string", "str"):
                continue
            id_like = bool(_ID_LIKE_KEYS.search(str(col)))
            for value in df[col].dropna().unique():
                text = value if isinstance(value, str) else json.dumps(_jsonable(value), ensure_ascii=False)
                for kind, hit in scan_text(text, phones=not id_like):
                    add(kind, f"column {col}", hit)
        return out
    if suffix in (".duckdb", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".ttf", ".pdf", ".zip"):
        return out
    try:
        text = _read_bytes(path).decode("utf-8", errors="replace")
    except OSError:
        return out
    if suffix == ".jsonl":
        for no, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                for kind, hit in scan_text(line):
                    add(kind, f"line {no}", hit)
                continue
            for kind, where, hit in scan_json(row):
                add(kind, f"line {no} {where}", hit)
        return out
    if suffix == ".json":
        try:
            doc = json.loads(text)
        except ValueError:
            doc = None
        if doc is not None:
            for kind, where, hit in scan_json(doc):
                add(kind, where, hit)
            return out
    if suffix == ".csv":
        reader = csv.reader(io.StringIO(text))
        header = next(reader, [])
        id_like = [bool(_ID_LIKE_KEYS.search(h)) for h in header]
        for h in header:
            if PERSON_KEY_RE.match(h):
                add("person_field", f"column {h}", h)
        for no, row in enumerate(reader, start=2):
            for i, cell in enumerate(row):
                if not cell:
                    continue
                col = header[i] if i < len(header) else f"#{i}"
                for kind, hit in scan_text(cell, phones=not (i < len(id_like) and id_like[i])):
                    add(kind, f"row {no} column {col}", hit)
        return out
    if suffix in _TEXT_SUFFIXES or suffix == ".json":
        for kind, where, hit in _scan_lines(text):
            add(kind, where, hit)
        if suffix in (".html", ".htm"):
            for doc in _embedded_json(text):
                for kind, where, hit in scan_json(doc):
                    if kind == "person_field":  # text-level hits were already reported above
                        add(kind, f"embedded json {where}", hit)
    return out


def _jsonable(value: Any) -> Any:
    if hasattr(value, "tolist"):
        return _jsonable(value.tolist())
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    return value if isinstance(value, str | int | float | bool) or value is None else str(value)


def iter_files(roots: Iterable[Path]) -> Iterator[Path]:
    for root in roots:
        if root.is_file():
            yield root
        elif root.is_dir():
            for p in sorted(root.rglob("*")):
                if p.is_file() and not (set(p.parts) & _SKIP_DIRS):
                    yield p


def audit_paths(roots: Iterable[Path], base: Path | None = None) -> list[Finding]:
    """Scan files and directories; returns de-duplicated findings in a stable order."""
    findings: dict[tuple[str, str, str, str], Finding] = {}
    for path in iter_files(roots):
        rel = str(path.relative_to(base)) if base and path.is_relative_to(base) else str(path)
        for f in scan_file(path, rel):
            findings.setdefault((f.path, f.kind, f.where, f.excerpt), f)
    return sorted(findings.values(), key=lambda f: (f.path, f.kind, f.where, f.excerpt))
