from __future__ import annotations

import datetime as dt

import numpy as np

from talent_atlas.lifecycle.reposts import (
    MinHasher,
    assign_lineages,
    detect_reposts,
    duplicate_groups,
    jaccard,
    lsh_candidate_pairs,
    shingles,
)

BASE = ("We are seeking a senior scientist to join our oncology discovery group in Boston. "
        "You will design and execute in vivo pharmacology studies, analyse PK/PD data and "
        "present results to project teams. A PhD in pharmacology with five years of industry "
        "experience is required. Experience with flow cytometry and cell culture is preferred.") * 2
OTHER = ("The territory sales representative will engage healthcare professionals across the "
         "Midwest, meet quarterly sales targets and coordinate with marketing on product launch "
         "activities. A bachelor's degree and a valid driving licence are required.") * 2


def post(key, title, desc_hash, first, closed=None, loc="Boston, MA", left_truncated=False):
    return {"posting_key": f"acme:workday:{key}", "company": "acme", "title": title,
            "description_hash": desc_hash, "first_seen": first, "closed_at": closed,
            "locations": [{"raw": loc}] if loc else [], "left_truncated": left_truncated}


def test_jaccard_and_shingles_by_hand():
    a = shingles("a b c d e f", k=5)  # {abcde, bcdef}
    b = shingles("a b c d e g", k=5)  # {abcde, bcdeg}
    assert len(a) == 2 and len(a & b) == 1
    assert jaccard(a, b) == 1 / 3
    assert jaccard(set(), set()) == 1.0 and jaccard(a, set()) == 0.0


def test_minhash_estimates_jaccard_and_is_deterministic():
    s1 = shingles(BASE)
    s2 = shingles(BASE + " This role has been re-opened.")
    s3 = shingles(OTHER)
    h = MinHasher(num_perm=256)
    est = MinHasher.estimate(h.signature(s1), h.signature(s2))
    assert abs(est - jaccard(s1, s2)) < 0.1 and est > 0.8
    assert MinHasher.estimate(h.signature(s1), h.signature(s3)) < 0.1
    assert np.array_equal(h.signature(s1), MinHasher(num_perm=256).signature(s1))


def test_lsh_finds_near_duplicates_only():
    h = MinHasher()
    sigs = {"a": h.signature(shingles(BASE)), "b": h.signature(shingles(BASE + " Re-opened.")),
            "c": h.signature(shingles(OTHER))}
    assert lsh_candidate_pairs(sigs) == {("a", "b")}


def test_repost_under_new_id_is_linked():
    d = lambda i: dt.date(2026, 1, 1) + dt.timedelta(days=i)  # noqa: E731
    descriptions = {"h1": BASE, "h2": BASE + " This role has been re-opened.", "h3": OTHER}
    postings = [
        post("old", "Senior Scientist, Oncology", "h1", d(0), closed=d(20)),
        post("new", "Senior Scientist, Oncology (R-99999)", "h2", d(23)),
        post("unrelated", "Territory Sales Representative", "h3", d(23)),
    ]
    links = detect_reposts(postings, descriptions)
    assert len(links) == 1
    assert links[0]["posting_key"].endswith(":new") and links[0]["repost_of"].endswith(":old")
    assert links[0]["method"] == "text+title" and links[0]["similarity"] >= 0.85


def test_repost_needs_predecessor_to_have_closed_nearby_and_share_a_location():
    d = lambda i: dt.date(2026, 1, 1) + dt.timedelta(days=i)  # noqa: E731
    descriptions = {"h1": BASE, "h2": BASE}
    still_open = [post("old", "Scientist", "h1", d(0)), post("new", "Scientist", "h2", d(10))]
    assert detect_reposts(still_open, descriptions) == []  # concurrent twins are duplicates, not reposts
    long_ago = [post("old", "Scientist", "h1", d(0), closed=d(5)), post("new", "Scientist", "h2", d(200))]
    assert detect_reposts(long_ago, descriptions) == []
    elsewhere = [post("old", "Scientist", "h1", d(0), closed=d(5), loc="Basel, Switzerland"),
                 post("new", "Scientist", "h2", d(8), loc="Boston, MA")]
    assert detect_reposts(elsewhere, descriptions) == []


def test_retitled_repost_needs_near_identical_text():
    d = lambda i: dt.date(2026, 1, 1) + dt.timedelta(days=i)  # noqa: E731
    template_reuse = [post("old", "Scientist I", "h1", d(0), closed=d(5)), post("new", "Scientist II", "h2", d(6))]
    # same template, 85% similar, different title: NOT a repost
    partly = BASE[: int(len(BASE) * 0.9)] + " completely different closing paragraph about another role entirely here"
    assert detect_reposts(template_reuse, {"h1": BASE, "h2": partly}) == []
    # identical text with a tweaked title: repost
    links = detect_reposts(template_reuse, {"h1": BASE, "h2": BASE})
    assert len(links) == 1 and links[0]["method"] == "text"


def test_title_and_location_match_without_text_is_weak_evidence():
    d = lambda i: dt.date(2026, 1, 1) + dt.timedelta(days=i)  # noqa: E731
    postings = [post("old", "Scientist", None, d(0), closed=d(5)), post("new", "Scientist", None, d(6))]
    links = detect_reposts(postings, {})
    assert links[0]["method"] == "title+location" and links[0]["similarity"] is None


def test_lineage_chains_and_duplicate_groups():
    links = [{"posting_key": "b", "repost_of": "a"}, {"posting_key": "c", "repost_of": "b"}]
    assert assign_lineages(["a", "b", "c", "z"], links) == {"a": "a", "b": "a", "c": "a", "z": "z"}
    dupes = duplicate_groups([
        post("p1", "Scientist", "h1", dt.date(2026, 1, 1), loc="Boston, MA"),
        post("p2", "Scientist", "h1", dt.date(2026, 1, 1), loc="San Diego, CA"),
        post("p3", "Scientist", "h9", dt.date(2026, 1, 1)),
    ])
    assert dupes == {"acme:workday:p1": "acme:workday:p1", "acme:workday:p2": "acme:workday:p1"}
