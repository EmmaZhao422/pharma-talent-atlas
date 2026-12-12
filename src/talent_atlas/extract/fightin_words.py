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
from typing import Any

import numpy as np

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


# ---------------------------------------------------------------------- matrix form + bootstrap
def log_odds_matrix(counts: np.ndarray, prior_scale: float = 1000.0) -> tuple[np.ndarray, np.ndarray]:
    """One-vs-rest ``(delta, z)`` for every (group, term) cell of a ``(G, V)`` count matrix.

    Same formula as :func:`log_odds_dirichlet` (tested to agree), vectorised. Terms that
    occur nowhere get ``delta = z = 0``.
    """
    counts = np.asarray(counts, dtype=float)
    total = counts.sum(axis=0)
    n_total = total.sum()
    if n_total <= 0:
        return np.zeros_like(counts), np.zeros_like(counts)
    a = prior_scale * total / n_total
    n_i = counts.sum(axis=1, keepdims=True)
    y_j = total[None, :] - counts
    n_j = n_total - n_i
    with np.errstate(divide="ignore", invalid="ignore"):
        delta = np.log((counts + a) / (n_i + prior_scale - counts - a)) - np.log(
            (y_j + a) / (n_j + prior_scale - y_j - a)
        )
        z = delta / np.sqrt(1.0 / (counts + a) + 1.0 / (y_j + a))
    dead = total <= 0
    delta[:, dead] = 0.0
    z[:, dead] = 0.0
    return np.nan_to_num(delta), np.nan_to_num(z)


def distinctive_from_presence(
    presence: Any,
    groups: list[str],
    vocab: list[str] | tuple[str, ...],
    *,
    clusters: list[str] | None = None,
    top_k: int = 30,
    min_docs: int = 5,
    prior_scale: float = 1000.0,
    n_boot: int = 200,
    seed: int = 0,
) -> list[dict[str, Any]]:
    """Distinctive terms per group from a documents x vocabulary presence matrix, with
    cluster-bootstrap confidence intervals for the log-odds.

    ``presence`` is a scipy sparse (or dense) 0/1 matrix, one row per distinct description;
    ``groups[d]`` is the row's group (company, function). The count of a term in a group is
    the number of the group's descriptions that contain it, so a posting counts once however
    often it repeats a word.

    Uncertainty. The analytic z-score of Monroe et al. treats every count as an independent
    draw. Postings are not independent: one template is advertised in 200 sales territories.
    The bootstrap therefore resamples **clusters** (``clusters[d]``, by default the group's
    two-word title stem; each description its own cluster if ``None``) with replacement
    inside every group, recomputes the log-odds each time and reports the 2.5% / 97.5%
    percentiles as ``delta_lo`` / ``delta_hi``. A term whose interval includes 0 is flagged
    ``stable = False``: its apparent distinctiveness rests on one or two templates.
    """
    import scipy.sparse as sp

    x = sp.csr_matrix(presence, dtype=np.float64)
    n_docs, n_terms = x.shape
    if n_docs == 0 or n_terms == 0:
        return []
    names = sorted(set(groups))
    if len(names) < 2:
        return []
    g_index = np.array([names.index(g) for g in groups])
    member = sp.csr_matrix(
        (np.ones(n_docs), (g_index, np.arange(n_docs))), shape=(len(names), n_docs)
    )
    counts = np.asarray((member @ x).todense())
    delta, z = log_odds_matrix(counts, prior_scale)
    total = counts.sum(axis=0)

    # candidates: the top_k terms per group that pass the document filter
    chosen: list[np.ndarray] = []
    for gi in range(len(names)):
        ok = np.nonzero(counts[gi] >= min_docs)[0]
        order = ok[np.lexsort((ok, -z[gi, ok]))][:top_k]
        chosen.append(order)

    # cluster bootstrap inside each group
    boot = [np.empty((n_boot, len(c))) for c in chosen]
    if n_boot > 0:
        rng = np.random.default_rng(seed)
        cl = clusters if clusters is not None else [str(i) for i in range(n_docs)]
        cluster_rows: list[list[np.ndarray]] = []
        for gi in range(len(names)):
            rows = np.nonzero(g_index == gi)[0]
            by_cluster: dict[str, list[int]] = {}
            for r in rows:
                by_cluster.setdefault(cl[r], []).append(int(r))
            cluster_rows.append([np.array(v) for _, v in sorted(by_cluster.items())])
        for b in range(n_boot):
            weight = np.zeros(n_docs)
            for parts in cluster_rows:
                if not parts:
                    continue
                draw = rng.integers(0, len(parts), size=len(parts))
                for k, n in zip(*np.unique(draw, return_counts=True), strict=True):
                    weight[parts[k]] += n
            counts_b = np.asarray((member.multiply(weight[None, :]).tocsr() @ x).todense())
            delta_b, _ = log_odds_matrix(counts_b, prior_scale)
            for gi, cols in enumerate(chosen):
                boot[gi][b] = delta_b[gi, cols]

    out: list[dict[str, Any]] = []
    for gi, name in enumerate(names):
        cols = chosen[gi]
        if n_boot > 0 and len(cols):
            lo = np.percentile(boot[gi], 2.5, axis=0)
            hi = np.percentile(boot[gi], 97.5, axis=0)
        else:
            lo = hi = np.full(len(cols), np.nan)
        for rank, (col, lo_c, hi_c) in enumerate(zip(cols, lo, hi, strict=True), start=1):
            out.append(
                {
                    "group": name, "rank": rank, "term": vocab[col],
                    "z": round(float(z[gi, col]), 3), "delta": round(float(delta[gi, col]), 4),
                    "delta_lo": None if np.isnan(lo_c) else round(float(lo_c), 4),
                    "delta_hi": None if np.isnan(hi_c) else round(float(hi_c), 4),
                    "stable": bool(lo_c > 0) if not np.isnan(lo_c) else None,
                    "count_group": int(counts[gi, col]),
                    "count_rest": int(total[col] - counts[gi, col]),
                }
            )
    return out
