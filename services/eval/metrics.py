"""Metrics for the Step 4 retrieval eval (definitions fixed in D14).

Deliberately small and explicit: a metric that is not defined here does not appear in
`docs/results.md`, and the runner records `METRIC_DEFINITIONS` alongside every run so a
number can always be traced back to the rule that produced it.

One gold item asks one question about one contract. Retrieval searches the whole 1659-
chunk corpus, so an item is correct only when a retrieved chunk comes from the expected
document **and** the expected page. Document-level hits are reported too, because a page
miss with a document hit usually means the D7 page derivation is at fault, not retrieval.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from packages.core.text import normalise

DEFAULT_KS = (1, 3, 8)


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion (95% by default).

    Used for every published rate so a point estimate on n=30 is never quoted without
    its uncertainty. Returns (low, high) clamped to [0, 1].
    """
    if n <= 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1.0 + (z * z) / n
    centre = p + (z * z) / (2 * n)
    half = z * ((p * (1 - p) + (z * z) / (4 * n)) / n) ** 0.5
    low = (centre - half) / denom
    high = (centre + half) / denom
    return (max(0.0, low), min(1.0, high))

METRIC_DEFINITIONS = {
    "page_rank": (
        "1-based rank of the first retrieved chunk whose doc_id and page both equal the "
        "gold item's; None when no such chunk is in the returned list"
    ),
    "recall@k": "share of gold items whose page_rank is <= k (an item is either in the top k or not)",
    "mrr@k": "mean of 1/page_rank over all items, counting items not found in the top k as 0",
    "doc_recall@k": (
        "share of gold items with a chunk from the right document anywhere in the top k, "
        "ignoring page -- the contract-hit rate, since the gold questions name no contract"
    ),
    "identified@k": (
        "number of gold items whose contract appears anywhere in the top k; the denominator of "
        "clause_recall_given_contract@k"
    ),
    "page_or_adjacent@k": (
        "share of gold items with a top-k chunk from the right document on the expected page **or "
        "on an adjacent page**. Mechanical ceiling: it cannot tell a clause continuing over a "
        "page break from a different article that happens to sit next door, so it is reported "
        "beside recall@k, never in place of it (D18)"
    ),
    "clause_recall_given_contract@k": (
        "among the gold items whose contract was identified in the top k, the share whose "
        "expected page was also in it. recall@k = doc_recall@k * this, so it separates 'wrong "
        "agreement' from 'right agreement, wrong page'; None when nothing was identified"
    ),
    "answer_coverage": (
        "share of gold items that produced an answer at all; provider failures count against "
        "coverage, never silently out of the denominator"
    ),
    "answer_containment": (
        "share of **all** gold items whose generated answer contains the normalised CUAD answer "
        "span verbatim; an item with no answer counts as not contained. Strict -- a correct "
        "paraphrase scores 0, so this is a floor, not a measure of legal correctness"
    ),
    "answer_citation_correct": (
        "share of **all** gold items where the answer cited the expected document and page, "
        "independent of whether the wording matched; no answer counts as not correct"
    ),
    "grounded": (
        "share of **answered** items where the model cited at least one retrieved passage. "
        "This is NOT citation verification: it only checks that a cited rank was in the "
        "passages sent, not that the passage supports the claim. Alias: cited_retrieved_passage."
    ),
}


def page_rank(hits: Sequence[dict[str, Any]], doc_id: str, page: int) -> int | None:
    """Rank of the first hit that cites exactly this document page."""
    for rank, hit in enumerate(hits, start=1):
        if hit["doc_id"] == doc_id and hit["page"] == page:
            return rank
    return None


def doc_rank(hits: Sequence[dict[str, Any]], doc_id: str) -> int | None:
    """Rank of the first hit from this document, whatever page it cites."""
    for rank, hit in enumerate(hits, start=1):
        if hit["doc_id"] == doc_id:
            return rank
    return None


def page_or_adjacent(row: dict[str, Any], k: int) -> bool:
    """Is the expected page, or a page next to it, among this item's top-k hits of that document?

    Adjacency is used only as a ceiling: a continuation page and a neighbouring different
    article are indistinguishable without the page text (D18, `services/eval/audit_pages.py`).
    """
    if row.get("page_rank") is not None and row["page_rank"] <= k:
        return True
    return any(
        hit["doc_id"] == row["doc_id"] and abs(hit["page"] - row["expected_page"]) == 1
        for hit in (row.get("hits") or [])[:k]
    )


def summarise(
    rows: Iterable[dict[str, Any]], ks: Sequence[int] = DEFAULT_KS
) -> dict[str, Any]:
    """Aggregate per-item `page_rank` / `doc_rank` into the published metrics."""
    rows = list(rows)
    if not rows:
        raise ValueError("no items to score")
    top_k = max(ks)
    metrics: dict[str, Any] = {"items": len(rows)}
    for k in ks:
        metrics[f"recall@{k}"] = round(
            sum(
                1
                for row in rows
                if row["page_rank"] is not None and row["page_rank"] <= k
            )
            / len(rows),
            4,
        )
        metrics[f"doc_recall@{k}"] = round(
            sum(
                1
                for row in rows
                if row["doc_rank"] is not None and row["doc_rank"] <= k
            )
            / len(rows),
            4,
        )
        identified = [
            row for row in rows if row["doc_rank"] is not None and row["doc_rank"] <= k
        ]
        on_page = [
            row
            for row in identified
            if row["page_rank"] is not None and row["page_rank"] <= k
        ]
        metrics[f"page_or_adjacent@{k}"] = round(
            sum(1 for row in rows if page_or_adjacent(row, k)) / len(rows), 4
        )
        metrics[f"identified@{k}"] = len(identified)
        metrics[f"clause_recall_given_contract@{k}"] = (
            round(len(on_page) / len(identified), 4) if identified else None
        )
    metrics[f"mrr@{top_k}"] = round(
        sum(
            1.0 / row["page_rank"]
            for row in rows
            if row["page_rank"] is not None and row["page_rank"] <= top_k
        )
        / len(rows),
        4,
    )
    metrics["page_miss_but_doc_hit"] = sum(
        1
        for row in rows
        if row["page_rank"] is None
        and row["doc_rank"] is not None
        and row["doc_rank"] <= top_k
    )
    return metrics


def answer_contains_expected(answer: str | None, expected_text: str) -> bool:
    """Strict containment: the answer repeats the gold span (normalised), or it does not.

    Deliberately crude. An answer can be right and phrased differently and still score 0, so
    this number is a floor, not a grade -- state that wherever the number is published.
    """
    if not answer:
        return False
    needle = normalise(expected_text)
    return bool(needle) and needle in normalise(answer)


def summarise_answers(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Answer-side metrics over **all** gold items, so provider failures cannot inflate them.

    `answer_coverage` exposes how many items actually got an answer; when it is below 1.0 the
    two correctness rates are a lower bound that includes outages, and must be published with
    the coverage figure attached.
    """
    rows = list(rows)
    answered = [row for row in rows if row.get("answer") is not None]
    if not rows:
        return {
            "answered": 0,
            "answer_coverage": 0.0,
            "answer_containment": 0.0,
            "answer_containment_answered": 0.0,
            "answer_citation_correct": 0.0,
            "answer_citation_correct_answered": 0.0,
            "grounded": 0.0,
            "cited_retrieved_passage": 0.0,
        }
    containment_all = sum(1 for row in rows if row.get("answer_contains_expected"))
    citation_all = sum(1 for row in rows if row.get("cited_expected_page"))
    containment_ans = sum(1 for row in answered if row.get("answer_contains_expected"))
    citation_ans = sum(1 for row in answered if row.get("cited_expected_page"))
    grounded_rate = (
        round(sum(1 for row in answered if row.get("grounded")) / len(answered), 4)
        if answered
        else 0.0
    )
    return {
        "answered": len(answered),
        "answer_coverage": round(len(answered) / len(rows), 4),
        "answer_containment": round(containment_all / len(rows), 4),
        "answer_containment_answered": round(
            containment_ans / len(answered), 4
        ) if answered else 0.0,
        "answer_citation_correct": round(citation_all / len(rows), 4),
        "answer_citation_correct_answered": round(
            citation_ans / len(answered), 4
        ) if answered else 0.0,
        "grounded": grounded_rate,
        "cited_retrieved_passage": grounded_rate,
    }


def run_wilson_intervals(
    metrics: dict[str, Any], n_items: int, n_answered: int = 0
) -> dict[str, list[float]]:
    """Wilson 95% intervals for every binomial rate in a run's metrics dict.

    Stored on the run file so a published number carries its uncertainty without
    recomputation. Rates whose denominator is zero are skipped (interval undefined).
    """
    out: dict[str, list[float]] = {}
    for key, value in metrics.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if key.startswith("clause_recall_given_contract@"):
            k = key.rsplit("@", 1)[-1]
            denom = metrics.get(f"identified@{k}", 0)
        elif key in (
            "answer_containment_answered",
            "answer_citation_correct_answered",
            "grounded",
            "cited_retrieved_passage",
        ):
            denom = n_answered
        elif key.startswith(("recall@", "doc_recall@", "page_or_adjacent@")) or key in (
            "answer_coverage",
            "answer_containment",
            "answer_citation_correct",
        ):
            denom = n_items
        else:
            continue
        if not denom:
            continue
        successes = round(float(value) * denom)
        lo, hi = wilson_interval(successes, denom)
        out[key] = [round(lo, 4), round(hi, 4)]
    return out
