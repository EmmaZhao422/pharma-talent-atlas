"""Text utilities: hashing, HTML to text, PII scrubbing, normalisation."""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
import unicodedata
from typing import Any

from bs4 import BeautifulSoup, NavigableString, Tag

_BLOCK_TAGS = {
    "p", "div", "section", "article", "ul", "ol", "table", "tr", "h1", "h2", "h3", "h4",
    "h5", "h6", "blockquote", "header", "footer", "pre",
}
_WS_RE = re.compile(r"[ \t ​‌‍﻿]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Conservative phone pattern: needs 10+ digits with separators so that salary figures,
# requisition numbers and years are not removed.
_PHONE_RE = re.compile(
    r"(?<![\w$€£.,-])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)|\d{3})[\s.-]\d{3,4}[\s.-]\d{4}(?![\w,.]?\d)"
)
# "Recruiter: Jane Doe", "Hiring Manager - J. Doe", "Ansprechpartner: ..." label lines.
_CONTACT_LABEL_RE = re.compile(
    r"(?im)\b(recruiter|hiring manager|talent (?:acquisition )?(?:partner|specialist|advisor)|"
    r"contact person|your contact|ansprechpartner(?:in)?|kontakt(?:person)?)\s*[:\-–]\s*[^\n]{2,80}"
)
# "... please contact Jane Doe ..." / "reach out to Dr. John Smith": drop the name only.
_CONTACT_NAME_RE = re.compile(
    r"(?P<lead>\b(?:[Cc]ontact|[Rr]each out to|[Cc]all|[Ee]-?mail)\s+(?:our\s+|the\s+)?"
    r"(?:(?:recruiter|hiring manager|colleague|[A-Z][A-Za-z]+ [A-Z][A-Za-z]+ (?:Manager|Partner)),?\s+)?)"
    r"(?!Human |Talent |Customer |People |Our |The |Your |Us\b|HR\b)"
    r"(?:(?:Mr|Ms|Mrs|Dr|Prof)\.?\s+)?[A-Z][a-zà-ÿ]+(?:[ -][A-Z][a-zà-ÿ]+){1,2}\b"
)


# "Your HR Recruiting Manager for this position is Jane Doe"
_CONTACT_IS_RE = re.compile(
    r"(?P<lead>\b(?:[Rr]ecruit\w*|[Mm]anager|[Pp]artner|[Cc]ontact(?: person)?)\b[^.\n]{0,40}?\bis:?\s+)"
    r"(?:(?:Mr|Ms|Mrs|Dr|Prof)\.?\s+)?[A-Z][a-zà-ÿ]+(?:[ -][A-Z][a-zà-ÿ]+){1,2}\b"
)


def sha256_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def stable_json(obj: Any) -> str:
    """Deterministic JSON serialisation (sorted keys, no whitespace) used for hashing."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def html_to_text(html: str | None) -> str:
    """Convert an ATS description (HTML, possibly entity-escaped) into clean plain text.

    Paragraph and list structure is preserved as newlines because downstream boilerplate
    detection works on paragraphs. List items are prefixed with ``- ``.
    """
    if not html:
        return ""
    # Greenhouse double-escapes its HTML (``&lt;p&gt;``); unescape once if no real tags exist.
    if "<" not in html and "&lt;" in html:
        html = html_lib.unescape(html)
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    out: list[str] = []

    def walk(node: Tag) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                out.append(str(child))
            elif isinstance(child, Tag):
                name = child.name.lower()
                if name == "br":
                    out.append("\n")
                elif name == "li":
                    out.append("\n- ")
                    walk(child)
                    out.append("\n")
                elif name in _BLOCK_TAGS:
                    out.append("\n\n")
                    walk(child)
                    out.append("\n\n")
                else:
                    walk(child)

    walk(soup)
    return normalize_whitespace("".join(out))


def normalize_whitespace(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    lines = [_WS_RE.sub(" ", line).strip() for line in text.replace("\r", "\n").split("\n")]
    text = "\n".join(lines)
    # "- \n text" artefacts from <li><p>..</p></li>
    text = re.sub(r"-\s*\n+\s*(?=\S)", "- ", text)
    return _MULTI_NL_RE.sub("\n\n", text).strip()


def scrub_pii(text: str) -> str:
    """Remove recruiter contact details from text: e-mail addresses, phone numbers,
    "Recruiter: <name>" label lines and names following "please contact".

    Best effort by design (regex, no NER): see docs/legal_ethics.md for the residual risk.
    """
    text = _EMAIL_RE.sub("[email removed]", text)
    text = _PHONE_RE.sub("[phone removed]", text)
    text = _CONTACT_LABEL_RE.sub(lambda m: f"{m.group(1)}: [name removed]", text)
    text = _CONTACT_IS_RE.sub(lambda m: f"{m.group('lead')}[name removed]", text)
    return _CONTACT_NAME_RE.sub(lambda m: f"{m.group('lead')}[name removed]", text)


def clean_description(html: str | None) -> str:
    """HTML → text → PII scrub. The single entry point adapters should use."""
    return scrub_pii(html_to_text(html))


def normalize_title(title: str) -> str:
    """Lower-cased, punctuation-light title used for repost matching (not for display)."""
    t = unicodedata.normalize("NFKC", title).lower()
    t = re.sub(r"\b(r|req|jr|job)?[-#]?\d{4,}\b", " ", t)  # embedded requisition numbers
    t = re.sub(r"[^a-z0-9+/&]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def slugify(value: str) -> str:
    v = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", v.lower()).strip("-")


def paragraphs(text: str) -> list[str]:
    """Split clean text into paragraphs (blank-line separated; list items stay together)."""
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


_EN_FUNCTION_WORDS = frozenset(
    "the and of to in for with is are you will our we a an on as be or this that by at from".split()
)
_WORD_RE = re.compile(r"[A-Za-zÀ-ÿ]+")


def english_share(text: str) -> float:
    """Share of tokens that are common English function words (0.0 for empty text)."""
    words = _WORD_RE.findall(text.lower())
    if not words:
        return 0.0
    return sum(1 for w in words if w in _EN_FUNCTION_WORDS) / len(words)


def is_english(text: str, threshold: float = 0.12) -> bool:
    """Cheap language check: running English prose has ~25-35% function words; German,
    Danish, French, Spanish or Japanese text scores below 5%. Mixed bilingual postings
    land in between and count as English only above ``threshold``."""
    return english_share(text) >= threshold
