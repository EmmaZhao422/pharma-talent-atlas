"""The public term vocabulary and the per-description term sets built on it.

Why this exists. Description text is not committed (docs/legal_ethics.md). The first version
computed distinctive terms, topics and the function model from that text, so a site built
from the repository alone (which is what CI publishes) silently lost all three. Instead of
text, each description now contributes a **term set**: which terms of a fixed vocabulary
occur in its boilerplate-free text. Term sets are committed inside ``data/features``; every
corpus statistic is computed from them and is therefore reproducible from a fresh clone.

What a term set can and cannot reveal. The vocabulary (``resources/term_vocab.txt``) holds
4,000 unigrams and bigrams that occurred in at least 25 English descriptions from at least 3
different companies on 2026-12-12. A term set is unordered and has no counts, so the text
cannot be reconstructed from it, and a word that is specific to one employer (a recruiter's
name, an internal project) is not in the vocabulary at all. That is also why no "distinctive
term" on the site can be a person's name unless the same name is frequent at three companies.

The vocabulary is **append-only**: a term's id is its line number and never changes, so rows
written with an older vocabulary stay valid. Rebuild with ``scripts/build_term_vocab.py``
(needs the local description text).
"""

from __future__ import annotations

from functools import lru_cache
from importlib import resources

from talent_atlas.extract.fightin_words import tokenize


@lru_cache(maxsize=1)
def load_vocab() -> tuple[str, ...]:
    path = resources.files("talent_atlas.resources").joinpath("term_vocab.txt")
    if not path.is_file():
        return ()
    return tuple(line for line in path.read_text(encoding="utf-8").split("\n") if line)


@lru_cache(maxsize=1)
def _index() -> dict[str, int]:
    return {term: i for i, term in enumerate(load_vocab())}


def term_ids(text: str) -> list[int]:
    """Sorted ids of the vocabulary terms present in ``text`` (each at most once)."""
    index = _index()
    return sorted({index[t] for t in tokenize(text) if t in index})


def encode(ids: list[int]) -> list[int]:
    """Gap encoding of a sorted id list (first id, then differences): smaller on disk."""
    out, prev = [], 0
    for i in ids:
        out.append(i - prev)
        prev = i
    return out


def decode(gaps: list[int] | None) -> list[int]:
    out, total = [], 0
    for g in gaps or []:
        total += int(g)
        out.append(total)
    return out
