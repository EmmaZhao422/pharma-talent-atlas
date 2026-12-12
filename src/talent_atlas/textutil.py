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
_EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
# "jane.doe (at) example.com", "jane dot doe at example dot com"
_EMAIL_OBFUSCATED_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]{2,}\s*(?:\(at\)|\[at\]|\{at\}|\s+at\s+)\s*[A-Za-z0-9-]{2,}"
    r"\s*(?:\(dot\)|\[dot\]|\s+dot\s+)\s*[A-Za-z]{2,}\b",
    re.I,
)
_PROFILE_URL_RE = re.compile(
    r"(?:https?://)?(?:[a-z]{2,3}\.)?(?:linkedin\.com/(?:in|pub)|xing\.com/profile|twitter\.com|x\.com)/[^\s)>\]\"']+",
    re.I,
)
# Phone numbers. Three shapes, each needing separators or a prefix so that salary figures
# ("$120,000 - $150,000"), requisition numbers ("2026-10-1234", "R-123456") and years survive:
#   international  [redacted] / 0049 6151 72-0 / +44 (0)20 7123 4567
#   North American (617) 555-1234 / 617-555-1234 / 1-800-555-0199
#   label-led      Tel.: 06151 72-0 / Phone 030 1234567
_PHONE_INTL_RE = re.compile(
    r"(?<![\w+])(?:\+|00)[1-9]\d{0,2}[\s().\-/]{0,3}(?:\(0\)[\s.\-]?)?\d(?:[\s().\-/]{0,2}\d){6,13}(?!\d)"
)
_PHONE_NANP_RE = re.compile(
    r"(?<![\w$€£.,\-/])(?:1[\s.\-])?\(?\b[2-9]\d{2}\)?[\s.\-]\d{3}[\s.\-]\d{4}\b(?![\-/.]?\d)"
)
# national trunk-prefix form without a label: "01582 692870", "0203 862 2277", "030 1234 5678"
_PHONE_TRUNK_RE = re.compile(r"(?<![\w$€£.,\-/+])0\d{2,4}[\s\-]\d{3,4}(?:[\s\-]?\d{3,4}){1,2}(?![\-/.,]?\d)")
_PHONE_LABEL_RE = re.compile(
    r"(?i)(?P<label>\b(?:tel(?:ephone|efon|\.)?|phone|fon|mobile|mobil|handy|cell|fax|whatsapp)"
    r"\s*(?:no\.?|number|nr\.?|nummer)?\s*[:.]?\s*)\(?\+?\d[\d\s().\-/]{5,18}\d"
)
_ROLE_LABELS = (
    r"recruiter|sourcer|hiring manager|hiring lead|talent (?:acquisition )?(?:partner|specialist|advisor|"
    r"manager|lead)|contact person|your contact|point of contact|posted by|job poster|ansprechpartner(?:in)?|"
    r"ansprechperson|kontakt(?:person)?|personne à contacter|persona de contacto|contactpersoon|"
    r"kontaktperson|referente|担当者?|联系人|聯絡人"
)
# "Recruiter: Jane Doe", "Hiring Manager - J. Doe", "Ansprechpartner: ..." label lines: the rest
# of the line goes (over-scrubbing a description costs nothing; a surviving name does).
_CONTACT_LABEL_RE = re.compile(
    rf"(?im)\b({_ROLE_LABELS}|contact(?=[ \t]*:))[ \t]*[:\-–—][ \t]*[^\n]{{2,80}}"
)
_HONORIFIC = r"(?:(?:Mr|Ms|Mrs|Mx|Dr|Prof|Herr|Frau|Mme)\.?\s+)"
_PERSON = r"[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’]+(?:[ -][A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’]+){1,3}"
_NOT_A_NAME = (
    r"Human |Talent |Customer |People |Our |The |Your |Us\b|HR\b|IT\b|Global |Local |Corporate |"
    r"Medical |Clinical |Technical |Occupational |Employee |Recruiting |Recruitment |Support |"
    r"Service |Health |Safety |Quality |Regulatory |Compliance |Legal |Sales |Marketing |"
    r"Center |Centre |Lens |Information |Details |Person |Point "
)
# "... please contact Jane Doe ..." / "reach out to Dr. John Smith": drop the name only.
_CONTACT_NAME_RE = re.compile(
    r"(?P<lead>\b(?:[Cc]ontact|[Rr]each out to|[Cc]all|[Ee]-?mail|[Ww]rite to|[Aa]sk for|"
    r"[Gg]et in touch with|[Ss]peak (?:to|with)|wenden Sie sich (?:bitte )?an|kontaktieren Sie|"
    r"contactez|contacter|contacte a|contactar a|contattare|kontakte?|kontakta|ta kontakt med|"
    r"neem contact op met)\s+(?:our\s+|the\s+|your\s+)?"
    r"(?:(?:recruiter|hiring manager|colleague|[A-Z][A-Za-z]+ [A-Z][A-Za-z]+ (?:Manager|Partner)),?\s+)?)"
    rf"(?:{_HONORIFIC}[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’]+(?:[ -][A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’]+){{0,3}}|(?!{_NOT_A_NAME}){_PERSON})\b"
)
# "Your HR Recruiting Manager for this position is Jane Doe"
_CONTACT_IS_RE = re.compile(
    r"(?P<lead>\b(?:[Rr]ecruit\w*|[Mm]anager|[Pp]artner|[Cc]ontact(?: person)?)\b[^.\n]{0,40}?\bis:?\s+)"
    rf"{_HONORIFIC}?{_PERSON}\b"
)
# "Frau Sabine Schmidt", "Mr. Smith" anywhere (but not "Dr." alone: "Dr. Reddy's" is a company)
_HONORIFIC_NAME_RE = re.compile(
    r"\b(?:Mr|Ms|Mrs|Mx|Herr|Frau|Mme)\.?\s+[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’]+(?:[ -][A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’]+){0,2}\b"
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


_PLACEHOLDER_RE = re.compile(r"\[(?:email|phone|profile) removed\]")
_NAME_AT_LINE_START_RE = re.compile(
    r"^(?P<lead>[\s\-•*]*)(?:(?:Dr|Prof|Mr|Ms|Mrs)\.?\s+)?[A-ZÀ-ÖØ-Þ][\w'’\-]+(?:\s+[A-Z]\.)?"
    r"(?:\s+[A-ZÀ-ÖØ-Þ][\w'’\-]+){1,3}(?=\s*(?:[,;:(|/\[\-–—]|$))"
)


def _scrub_names_next_to_contacts(text: str) -> str:
    """A name on its own line directly above (or on the line of) an e-mail / phone number:

        Jane Doe                      ->   [name removed]
        Tel. [phone removed]               Tel. [phone removed]
    """
    lines = text.split("\n")
    # only short "contact card" lines count, not a paragraph that happens to hold a hotline
    marked = [len(line) <= 100 and bool(_PLACEHOLDER_RE.search(line)) for line in lines]
    for i, line in enumerate(lines):
        if not line.strip() or len(line) > 160:
            continue
        near = marked[i] or any(
            marked[j] for j in range(i + 1, min(i + 3, len(lines))) if j == i + 1 or not lines[i + 1].strip()
        )
        if near:
            lines[i] = _NAME_AT_LINE_START_RE.sub(lambda m: f"{m.group('lead')}[name removed]", line)
    return "\n".join(lines)


def scrub_pii(text: str) -> str:
    """Remove contact details of individuals from text: e-mail addresses (plain and
    "(at)/(dot)" forms), phone numbers (international, North American, label-led), personal
    profile URLs, "Recruiter: <name>" label lines and names following "please contact".

    Best effort by design (regex, no NER): a bare name in running prose survives. That
    residual risk is why description text is neither committed nor published, see
    docs/legal_ethics.md. ``scripts/audit_personal_data.py`` checks what *is* published.
    """
    text = _EMAIL_RE.sub("[email removed]", text)
    text = _EMAIL_OBFUSCATED_RE.sub("[email removed]", text)
    text = _PROFILE_URL_RE.sub("[profile removed]", text)
    text = _CONTACT_LABEL_RE.sub(lambda m: f"{m.group(1)}: [name removed]", text)
    text = _CONTACT_IS_RE.sub(lambda m: f"{m.group('lead')}[name removed]", text)
    text = _CONTACT_NAME_RE.sub(lambda m: f"{m.group('lead')}[name removed]", text)
    text = _HONORIFIC_NAME_RE.sub("[name removed]", text)
    text = _PHONE_INTL_RE.sub("[phone removed]", text)
    text = _PHONE_NANP_RE.sub("[phone removed]", text)
    text = _PHONE_TRUNK_RE.sub("[phone removed]", text)
    text = _PHONE_LABEL_RE.sub(lambda m: f"{m.group('label')}[phone removed]", text)
    return _scrub_names_next_to_contacts(text)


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
# Characters of scripts that are never English: CJK, kana, hangul, Cyrillic, Greek, Arabic,
# Hebrew, Thai, Devanagari.
_NON_LATIN_RE = re.compile(
    r"[\u0370-\u03ff\u0400-\u04ff\u0590-\u05ff\u0600-\u06ff\u0900-\u097f\u0e00-\u0e7f"
    r"\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]"
)
_SCRIPT_LANGS = (
    ("ja", re.compile(r"[\u3040-\u30ff]")),  # kana first: Japanese text also contains kanji
    ("ko", re.compile(r"[\uac00-\ud7af]")),
    ("zh", re.compile(r"[\u4e00-\u9fff]")),
    ("ru", re.compile(r"[\u0400-\u04ff]")),
    ("el", re.compile(r"[\u0370-\u03ff]")),
    ("ar", re.compile(r"[\u0600-\u06ff]")),
    ("he", re.compile(r"[\u0590-\u05ff]")),
    ("th", re.compile(r"[\u0e00-\u0e7f]")),
    ("hi", re.compile(r"[\u0900-\u097f]")),
)
# The most frequent function words per language (20-30 each): enough to tell the languages
# of pharma job postings apart; not a general-purpose language identifier.
_LANG_WORDS: dict[str, frozenset[str]] = {
    "en": frozenset("the and of to in for with is are you will our we a an on as be or this that by at from your have".split()),
    "de": frozenset("und der die das zu wir sie mit von für im den des ist sind oder auf als auch sowie bei eine einen einer ein nicht dich du ihre ihr uns zur zum werden wird dass".split()),
    "fr": frozenset("le la les des et en un une pour dans avec sur nous vous votre vos aux est sont au du de que qui par ou notre nos ce cette".split()),
    "es": frozenset("el los las del con para por que una como su sus más se es al lo en de y la un o nuestro nuestra son".split()),
    "pt": frozenset("os do dos das em um uma com não para por que como se ao na no nas nos de e da ou sua seu são nossa nosso".split()),
    "it": frozenset("il gli dei delle della che per non sono di da nel alla con una un le la e del in si come nostro nostra al dei".split()),
    "nl": frozenset("het een van voor op met zijn wij je jij aan bij ook de en in is dat die te als om naar onze ons".split()),
    "da": frozenset("og til af er på med det et som vi din dit har kan vil den en at i for de du vores eller der".split()),
    "sv": frozenset("och till av är på med det ett som vi din ditt har kan den en att i för de du vår våra eller".split()),
    "no": frozenset("og til av er på med det et som vi din ditt har kan den en å i for de du vår våre eller".split()),
    "pl": frozenset("i w z na do się nie jest oraz dla że o od po przez lub jak to a nasz nasze twoje".split()),
    "hu": frozenset("és a az hogy nem is egy vagy meg kell van valamint illetve számára által során mint mi ön".split()),
    "tr": frozenset("ve bir bu için ile da de olarak en gibi veya çok daha olan ile".split()),
}


def english_share(text: str) -> float:
    """Share of tokens that are common English function words (0.0 for empty text).

    Characters of non-Latin scripts count as non-English tokens: the first version looked at
    Latin-script words only, so a Chinese posting with an English header ("The Position")
    scored as English.
    """
    words = _WORD_RE.findall(text.lower())
    other = len(_NON_LATIN_RE.findall(text))
    total = len(words) + other / 2.0  # roughly two CJK characters per word
    if not total:
        return 0.0
    return sum(1 for w in words if w in _EN_FUNCTION_WORDS) / total


def is_english(text: str, threshold: float = 0.12) -> bool:
    """Cheap language check: running English prose has ~25-35% function words; German,
    Danish, French, Spanish or Japanese text scores below 5%. Mixed bilingual postings
    land in between and count as English only above ``threshold``."""
    return english_share(text) >= threshold


def detect_language(text: str) -> str:
    """ISO 639-1 code of the dominant language, or ``und`` (undetermined).

    Script decides first (a text that is more than 30% CJK / kana / hangul / Cyrillic ...
    by token weight is that language); for Latin-script text the language whose function
    words cover the largest share of tokens wins, if that share is at least 5%.
    """
    words = _WORD_RE.findall(text.lower())
    other = _NON_LATIN_RE.findall(text)
    total = len(words) + len(other) / 2.0
    if total < 5:
        return "und"
    if len(other) / 2.0 > 0.3 * total:
        joined = "".join(other)
        for code, rx in _SCRIPT_LANGS:
            if len(rx.findall(joined)) >= 0.15 * len(other):
                return code
        return "und"
    best, best_share = "und", 0.05
    for code, vocab in _LANG_WORDS.items():
        share = sum(1 for w in words if w in vocab) / total
        if share > best_share + (0.0 if code == "en" else 0.01):  # ties go to English
            best, best_share = code, share
    return best
