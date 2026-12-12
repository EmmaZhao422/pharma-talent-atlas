"""Distinctive-term discovery: weighted log-odds with an informative Dirichlet prior.

Monroe, Colaresi & Quinn (2008), "Fightin' Words: Lexical Feature Selection and Evaluation
for Identifying the Content of Political Conflict", Political Analysis 16(4), eqs. 15-22.

For word ``w`` in group ``i`` vs. group ``j`` with counts ``y``, totals ``n`` and prior
pseudo-counts ``a_w`` (``a_0 = sum_w a_w``)::

    delta_w = log[(y_wi + a_w) / (n_i + a_0 - y_wi - a_w)]
            - log[(y_wj + a_w) / (n_j + a_0 - y_wj - a_w)]
    var_w  ~= 1 / (y_wi + a_w) + 1 / (y_wj + a_w)
    z_w     = delta_w / sqrt(var_w)

The prior is *informative*: ``a_w`` is proportional to the word's frequency in the whole
corpus, scaled to ``prior_scale`` total pseudo-counts. This shrinks rare words (whose raw
log-odds are wild) and common words (which carry no signal) towards zero, unlike plain
TF-IDF or raw ratios.
"""

from __future__ import annotations

import itertools
import math
import re
from collections import Counter
from dataclasses import dataclass

_TOKEN_RE = re.compile(r"[a-z][a-z0-9+/&-]*[a-z0-9+]|[a-z]")
_ENGLISH_STOPWORDS = (
    "a an and are as at be been being by for from has have in is it its of on or that the "
    "their this to was were will with you your we our us they them he she his her can may "
    "must should would could not no all any each other such than then these those which who "
    "whom what when where how why if into out over under up down about above across after "
    "before between both during more most some very also etc per via within without including "
    "include includes included other others new well work working role job position team teams "
    "ability able experience experienced required requirements preferred strong skills skill "
    "knowledge years year responsibilities responsible ensure ensuring provide support "
    "supporting related relevant various multiple across key based using use used "
    # contraction tails, section headings and residue of URL / e-mail scrubbing
    "ll re ve don description additional information qualifications company overview summary "
    "apply applicants employer employees employment opportunity opportunities please email "
    "removed https http www com"
)
# Frequent function words of other languages: bilingual postings pass the English filter,
# and without this their German / French / Spanish / ... halves dominate the term lists.
_FOREIGN_STOPWORDS = (
    "und der die das zu wir du bei eine einen einer ein mit von für im den des ist sind "
    "oder auf als auch sowie uns ihre ihr dich deine dein sie nicht wird werden dass zur zum "
    "le la les du de et en un une pour dans avec sur nous vous votre vos aux est sont au "
    "el los las del con para por que una como su sus más se es al lo "
    "il gli dei delle della che per non sono di da nel alla "
    "og til af er på med det et som vi din dit har kan vil den "
    "het een van voor op met zijn wij je jij aan bij ook "
    "os do dos das em um uma com não"
)
STOPWORDS = frozenset(_ENGLISH_STOPWORDS.split()) | frozenset(_FOREIGN_STOPWORDS.split())


def tokenize(text: str, bigrams: bool = True) -> list[str]:
    """Lower-cased word tokens without stopwords, plus adjacent bigrams."""
    words = [w for w in _TOKEN_RE.findall(text.lower()) if w not in STOPWORDS and len(w) > 1]
    if not bigrams:
        return words
    return words + [f"{a} {b}" for a, b in itertools.pairwise(words)]


@dataclass(frozen=True)
class TermScore:
    term: str
    z: float
    delta: float
    count_group: int
    count_rest: int


def log_odds_dirichlet(
    counts_i: dict[str, int],
    counts_j: dict[str, int],
    prior: dict[str, float],
) -> dict[str, tuple[float, float]]:
    """Return ``{word: (delta, z)}`` for group i vs. group j under prior ``a_w``.

    Words absent from ``prior`` get a pseudo-count of 0 and are skipped (the prior must
    cover the vocabulary; build it from the union corpus).
    """
    n_i = sum(counts_i.values())
    n_j = sum(counts_j.values())
    a_0 = sum(prior.values())
    out: dict[str, tuple[float, float]] = {}
    for w, a_w in prior.items():
        if a_w <= 0:
            continue
        y_i = counts_i.get(w, 0)
        y_j = counts_j.get(w, 0)
        delta = math.log((y_i + a_w) / (n_i + a_0 - y_i - a_w)) - math.log(
            (y_j + a_w) / (n_j + a_0 - y_j - a_w)
        )
        var = 1.0 / (y_i + a_w) + 1.0 / (y_j + a_w)
        out[w] = (delta, delta / math.sqrt(var))
    return out


def distinctive_terms(
    group_tokens: dict[str, list[list[str]]],
    *,
    top_k: int = 30,
    prior_scale: float = 1000.0,
    min_count: int = 5,
    min_docs: int = 3,
) -> dict[str, list[TermScore]]:
    """One-vs-rest distinctive terms for every group.

    ``group_tokens`` maps a group name (company, period, ...) to its documents, each a token
    list. A term must occur ``min_count`` times in the group and in ``min_docs`` of the
    group's documents (so one long posting cannot dominate).
    """
    counts: dict[str, Counter[str]] = {}
    doc_freq: dict[str, Counter[str]] = {}
    total: Counter[str] = Counter()
    for g, docs in group_tokens.items():
        c: Counter[str] = Counter()
        df: Counter[str] = Counter()
        for doc in docs:
            c.update(doc)
            df.update(set(doc))
        counts[g], doc_freq[g] = c, df
        total.update(c)
    n_total = sum(total.values())
    if n_total == 0 or len(counts) < 2:
        return {g: [] for g in group_tokens}
    a_0 = prior_scale  # the prior pseudo-counts sum to prior_scale by construction
    out: dict[str, list[TermScore]] = {}
    for g in group_tokens:
        c_g = counts[g]
        n_i = sum(c_g.values())
        n_j = n_total - n_i
        scored: list[TermScore] = []
        # Only words that can pass the count filters are scored: the result is identical
        # to scoring the whole vocabulary (see log_odds_dirichlet) and far cheaper.
        for w, y_i in c_g.items():
            if y_i < min_count or doc_freq[g][w] < min_docs:
                continue
            a_w = prior_scale * total[w] / n_total
            y_j = total[w] - y_i
            delta = math.log((y_i + a_w) / (n_i + a_0 - y_i - a_w)) - math.log(
                (y_j + a_w) / (n_j + a_0 - y_j - a_w)
            )
            z = delta / math.sqrt(1.0 / (y_i + a_w) + 1.0 / (y_j + a_w))
            scored.append(TermScore(w, z, delta, y_i, y_j))
        scored.sort(key=lambda t: (-t.z, t.term))
        out[g] = scored[:top_k]
    return out
