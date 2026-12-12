"""Optional NMF topic model over boilerplate-free descriptions (exploratory)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from talent_atlas.extract.fightin_words import STOPWORDS


@dataclass
class TopicModel:
    topics: list[list[str]]  # top terms per topic
    doc_topic: np.ndarray  # (n_docs, n_topics), rows normalised to sum to 1 (or all-zero)


def fit_topics(
    texts: list[str], n_topics: int = 12, top_terms: int = 12, seed: int = 0
) -> TopicModel | None:
    """Fit NMF on TF-IDF. Returns ``None`` when the corpus is too small to be meaningful."""
    from sklearn.decomposition import NMF
    from sklearn.feature_extraction.text import TfidfVectorizer

    if len(texts) < 5 * n_topics:
        return None
    vec = TfidfVectorizer(
        lowercase=True, stop_words=list(STOPWORDS), ngram_range=(1, 2), min_df=5, max_df=0.5,
        sublinear_tf=True, max_features=8000, token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z+/-]{2,}\b",
    )
    try:
        x = vec.fit_transform(texts)
    except ValueError:
        return None
    if x.shape[1] < n_topics:
        return None
    nmf = NMF(n_components=n_topics, init="nndsvda", random_state=seed, max_iter=200)
    w = nmf.fit_transform(x)
    vocab = np.array(vec.get_feature_names_out())
    topics = [list(vocab[np.argsort(-comp)[:top_terms]]) for comp in nmf.components_]
    sums = w.sum(axis=1, keepdims=True)
    doc_topic = np.divide(w, sums, out=np.zeros_like(w), where=sums > 0)
    return TopicModel(topics, doc_topic)


def fit_topics_from_presence(
    presence: object, vocab: list[str] | tuple[str, ...], n_topics: int = 12, top_terms: int = 12, seed: int = 0
) -> TopicModel | None:
    """NMF on TF-IDF of a documents x vocabulary presence matrix (see extract/vocab.py):
    the same exploratory model as :func:`fit_topics`, but computable without description
    text. Terms present in more than half of the documents are dropped, as before."""
    import scipy.sparse as sp
    from sklearn.decomposition import NMF
    from sklearn.feature_extraction.text import TfidfTransformer

    x = sp.csr_matrix(presence, dtype=np.float64)
    if x.shape[0] < 5 * n_topics:
        return None
    df = np.asarray((x > 0).sum(axis=0)).ravel()
    keep = np.nonzero((df >= 5) & (df <= 0.5 * x.shape[0]))[0]
    if len(keep) < n_topics:
        return None
    xt = TfidfTransformer(sublinear_tf=True).fit_transform(x[:, keep])
    nmf = NMF(n_components=n_topics, init="nndsvda", random_state=seed, max_iter=200)
    w = nmf.fit_transform(xt)
    names = np.array([vocab[i] for i in keep])
    topics = [list(names[np.argsort(-comp, kind="stable")[:top_terms]]) for comp in nmf.components_]
    sums = w.sum(axis=1, keepdims=True)
    doc_topic = np.divide(w, sums, out=np.zeros_like(w), where=sums > 0)
    return TopicModel(topics, doc_topic)
