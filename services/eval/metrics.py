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
# A graded answer counts as a hit at this ROUGE-L F1. Fixed before measuring (D22): halfway
# between "shares the operative wording" and "paraphrase" -- the strict-containment floor sits
# at 1.0 and gave a correct paraphrase nothing, so the threshold must be below 1.0 to be graded.
GRADED_HIT_THRESHOLD = 0.5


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

CITATION_METRIC_DEFINITIONS = {
    "citation_sentence_support_rate": (
        "among sentences in answered items, the share for which at least one cited passage "
        "scores at or above the pre-registered cross-encoder support threshold (D32)"
    ),
    "citation_answer_support_rate": (
        "among answered items, the share whose every sentence has at least one cited passage "
        "scoring at or above the pre-registered cross-encoder support threshold (D32)"
    ),
    "citation_pair_support_rate": (
        "among (answer sentence, cited passage) pairs, the share the cross-encoder scores at "
        "or above the support threshold; a secondary diagnostic of citation precision (D32)"
    ),
}


METRIC_DEFINITIONS = {
    "page_rank": (
        "1-based rank of the first retrieved chunk whose doc_id and page both equal the "
        "gold item's; None when no such chunk is in the returned list"
    ),
    "recall@k": "share of gold items whose page_rank is <= k (an item is either in the top k or not)",
    "mrr@k": "mean of 1/page_rank over all items, counting items not found in the top k as 0",
    "span_rank": (
        "1-based rank of the first retrieved chunk whose normalised `text` contains the gold "
        "item's normalised `expected_text` verbatim; None when no returned chunk does (D34)"
    ),
    "span_recall@k": (
        "share of gold items whose span_rank is <= k: a chunk that carries the annotated clause "
        "itself, not merely its page. Bounded above by the chunking ceiling, because a span that "
        "is split by a window boundary or absent from the extracted text cannot be contained in "
        "any chunk (`services/eval/diagnose_spans.py` measures that ceiling, D34)"
    ),
    "span_mrr@k": "mean of 1/span_rank over all items, counting items whose span is not in the top k as 0",
    "span_coverage@k": (
        "mean over items of the largest share of the gold span's tokens, in order, found in one "
        "retrieved chunk (LCS / span tokens). Graded view of span_recall@k: a chunk that carries "
        "most of the clause scores near 1.0 without containing it verbatim; a chunk with no "
        "shared wording scores 0. A diagnostic, never a hit"
    ),
    "span_recall_given_doc@k": (
        "among the gold items whose contract was identified in the top k, the share whose span was "
        "also in it: separates 'wrong agreement' from 'right agreement, no chunk carries the clause'"
    ),
    "span_recall_given_page@k": (
        "among the gold items whose page was in the top k, the share whose chunk actually carried the "
        "span: the page-level hit rate minus this is the share of page hits that cite the right page "
        "with the wrong text on it"
    ),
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
    "stage1_doc_recall": (
        "two-stage runs only (D21): share of gold items whose contract survived stage one, i.e. "
        "the stage-one ceiling on every chunk-level number in the run"
    ),
    "drill_page_rank@Nxc": (
        "per-contract drill-down (D23): 1-based index in round-robin slot order (r-th best chunk "
        "of the i-th candidate contract, r = 1..c outer, stage-one order inner) of the first slot "
        "whose doc_id and page equal the gold item's; None when the page is not in the N x c pool"
    ),
    "drill_page_recall@Nxc": (
        "share of gold items with drill_page_rank@Nxc <= N x c, i.e. the gold page is in the pool "
        "of c passages from each of N identified contracts. The pool holds N x c slots, so this is "
        "order-free pool recall; the round-robin order only selects smaller prefixes and keeps the "
        "curve prefix-consistent (c=1 is a prefix of c=2). Slots are counted as a model would see "
        "them: duplicate pages are not deduplicated"
    ),
    "drill_contract_recall@N": (
        "per-contract drill-down (D23): share of gold items whose contract is among the N stage-one "
        "candidates. The ceiling: drill_page_recall can never exceed it, and "
        "drill_page_recall = drill_contract_recall * drill_clause_recall_given_contract"
    ),
    "drill_clause_recall_given_contract@Nxc": (
        "among gold items whose contract survived stage one, the share whose expected page is in the "
        "N x c drill pool. Separates 'wrong agreement' from 'right agreement, page not in its first "
        "c passages'; None when no contract was identified"
    ),
    "drill_slots_used@Nxc": (
        "mean number of slots actually returned per item at budget N x c; below the budget only when "
        "a candidate contract has fewer than c chunks"
    ),
    "drill_distinct_pages@Nxc": (
        "mean number of distinct (doc_id, page) pairs in the drill pool, beside drill_slots_used: "
        "duplicate pages consume slots as a model would see them"
    ),
    "unscoped_page_recall@B": (
        "equal-budget baseline for D23: share of the same gold items whose gold page is in the first "
        "B hits of one unscoped hybrid query (the recall@B family). The drill pool is only an "
        "improvement if it beats this at the same B"
    ),
    "clause_recall_given_contract@k": (
        "among the gold items whose contract was identified in the top k, the share whose "
        "expected page was also in it. recall@k = doc_recall@k * this, so it separates 'wrong "
        "agreement' from 'right agreement, wrong page'; None when nothing was identified"
    ),
    "baseline_recall@k": (
        "reranker runs only (D25): recall@k of the **same** candidate pool in its original RRF order, "
        "before the cross-encoder reorders it. Same items and same pool as the reranked arm, so the "
        "difference isolates the ordering and nothing else"
    ),
    "baseline_doc_recall@k": (
        "reranker runs only (D25): contract-hit rate of the same pool in its original RRF order"
    ),
    "baseline_mrr@k": (
        "reranker runs only (D25): MRR of the same pool in its original RRF order"
    ),
    "pool_page_recall@N": (
        "share of gold items whose page is anywhere in the N-deep fused candidate ordering: the ceiling "
        "of the depth curve (D26), and for reranker runs (D25) the ceiling before reranking, since "
        "reordering cannot create a hit the pool does not contain"
    ),
    "context_tokens@K": (
        "depth-curve runs only (D26): median over items of the summed `token_count` of the first K "
        "retrieved chunks. The passage-token context a model reads at that depth -- the price side of "
        "the dose-response, reported at every K"
    ),
    "rerank_ms_median": (
        "reranker runs only (D25): median wall time of the cross-encoder call per item, CPU, "
        "pool of `pool` candidates. The cost side of the pre-registered adoption rule"
    ),
    "answer_coverage": (
        "share of gold items that produced an answer at all; provider failures count against "
        "coverage, never silently out of the denominator"
    ),
    "answer_span_f1": (
        "mean ROUGE-L F1 between the generated answer and the normalised CUAD answer span, over "
        "**answered** items only (0..1, graded). Replaces verbatim containment as the headline: "
        "longest-common-subsequence overlap gives a correct paraphrase partial credit instead of 0"
    ),
    "answer_span_hit": (
        f"share of **all** gold items whose answer scores answer_span_f1 >= {GRADED_HIT_THRESHOLD} "
        "(a graded hit, not exact wording); no answer counts as a miss"
    ),
    "answer_span_hit_answered": (
        f"the same graded hit (answer_span_f1 >= {GRADED_HIT_THRESHOLD}) over **answered** items only"
    ),
    "answer_containment": (
        "LEGACY strict floor, kept for continuity with runs before 2026-11-29: share of **all** "
        "gold items whose answer contains the normalised CUAD span verbatim. A correct paraphrase "
        "scores 0, which is why answer_span_f1 supersedes it as the headline"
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
    **CITATION_METRIC_DEFINITIONS,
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


def span_rank(hits: Sequence[dict[str, Any]], expected_text: str) -> int | None:
    """Rank of the first hit whose text contains the whole gold span, verbatim (D34).

    Chunks are exact substrings of the page text, so a chunk either carries the annotated clause
    or it does not; there is no paraphrase to grade here. Normalisation is the same one the gold
    set was located with, so the comparison is made on the text the locator matched.
    """
    needle = normalise(expected_text)
    if not needle:
        return None
    for rank, hit in enumerate(hits, start=1):
        if needle in normalise(hit.get("text") or ""):
            return rank
    return None


def span_coverage(hits: Sequence[dict[str, Any]], expected_text: str) -> float:
    """Best share of the gold span's tokens, in order, carried by one hit (0..1).

    LCS over normalised tokens, divided by the span's token count. 1.0 means a single chunk
    contains the span; a value just under 1.0 is the signature of a span cut by a chunk
    boundary, which `span_rank` scores as a miss. Diagnostic only (D34).
    """
    gold = normalise(expected_text).split()
    if not gold:
        return 0.0
    best = 0.0
    for hit in hits:
        tokens = normalise(hit.get("text") or "").split()
        if not tokens or len(tokens) < len(gold) * best:
            continue
        best = max(best, _lcs_length(tokens, gold) / len(gold))
        if best >= 1.0:
            return 1.0
    return round(best, 4)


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
    if any("stage1_rank" in row for row in rows):
        metrics["stage1_doc_recall"] = round(
            sum(1 for row in rows if row.get("stage1_rank") is not None) / len(rows), 4
        )
    return metrics


def summarise_spans(
    rows: Iterable[dict[str, Any]], ks: Sequence[int] = DEFAULT_KS
) -> dict[str, Any]:
    """Aggregate the per-item span fields into the D34 metrics.

    Reads only fields `run_eval` records per item (`span_rank`, `span_coverage`, `doc_rank`,
    `page_rank`); a run made before D34 has none of them and yields nothing, which is why this
    is called only for retrieval runs and never back-filled into an old run file.
    """
    rows = list(rows)
    if not rows or "span_rank" not in rows[0]:
        return {}
    top_k = max(ks)
    metrics: dict[str, Any] = {}
    for k in ks:
        span_hit = [
            row
            for row in rows
            if row.get("span_rank") is not None and row["span_rank"] <= k
        ]
        identified = [
            row
            for row in rows
            if row.get("doc_rank") is not None and row["doc_rank"] <= k
        ]
        on_page = [
            row
            for row in rows
            if row.get("page_rank") is not None and row["page_rank"] <= k
        ]
        metrics[f"span_recall@{k}"] = round(len(span_hit) / len(rows), 4)
        metrics[f"span_recall_given_doc@{k}"] = (
            round(
                sum(
                    1
                    for row in identified
                    if row.get("span_rank") is not None and row["span_rank"] <= k
                )
                / len(identified),
                4,
            )
            if identified
            else None
        )
        metrics[f"span_recall_given_page@{k}"] = (
            round(
                sum(
                    1
                    for row in on_page
                    if row.get("span_rank") is not None and row["span_rank"] <= k
                )
                / len(on_page),
                4,
            )
            if on_page
            else None
        )
    metrics[f"span_mrr@{top_k}"] = round(
        sum(
            1.0 / row["span_rank"]
            for row in rows
            if row.get("span_rank") is not None and row["span_rank"] <= top_k
        )
        / len(rows),
        4,
    )
    metrics[f"span_coverage@{top_k}"] = round(
        sum(row.get("span_coverage") or 0.0 for row in rows) / len(rows), 4
    )
    return metrics


def answer_contains_expected(answer: str | None, expected_text: str) -> bool:
    """Strict containment: the answer repeats the gold span (normalised), or it does not.

    Kept as the legacy floor (D22). An answer can be right and phrased differently and still
    score 0, so this is not the headline metric; `answer_span_f1` grades the same comparison.
    """
    if not answer:
        return False
    needle = normalise(expected_text)
    return bool(needle) and needle in normalise(answer)


def _lcs_length(left: Sequence[str], right: Sequence[str]) -> int:
    """Length of the longest common subsequence of two token lists (ROUGE-L's core)."""
    if not left or not right:
        return 0
    previous = [0] * (len(right) + 1)
    for token in left:
        current = [0]
        for index, other in enumerate(right, start=1):
            if token == other:
                current.append(previous[index - 1] + 1)
            else:
                current.append(max(previous[index], current[index - 1]))
        previous = current
    return previous[-1]


def answer_span_f1(answer: str | None, expected_text: str) -> float:
    """Graded containment: ROUGE-L F1 between the answer and the gold span, 0..1.

    Longest-common-subsequence overlap over normalised tokens (D10, D22). Verbatim containment
    scores 1.0, so this is a strict generalisation of the old binary check rather than a
    different question; a paraphrase that keeps the operative wording scores high, and an answer
    with no shared wording still scores 0. Precision is measured against the whole answer, so an
    answer that pads a correct span with unrelated sentences is penalised.

    It remains a lexical measure: it cannot tell "governed by Delaware law" from "not governed
    by Delaware law", so it is reported beside citation accuracy, never as legal correctness.
    """
    if not answer:
        return 0.0
    predicted = normalise(answer).split()
    gold = normalise(expected_text).split()
    if not predicted or not gold:
        return 0.0
    overlap = _lcs_length(predicted, gold)
    if not overlap:
        return 0.0
    precision = overlap / len(predicted)
    recall = overlap / len(gold)
    return round(2 * precision * recall / (precision + recall), 4)


def answer_span_hit(answer: str | None, expected_text: str) -> bool:
    """Binary graded hit: does the answer reach `GRADED_HIT_THRESHOLD` ROUGE-L F1?"""
    return answer_span_f1(answer, expected_text) >= GRADED_HIT_THRESHOLD


def summarise_baseline(
    rows: Iterable[dict[str, Any]], ks: Sequence[int] = DEFAULT_KS, prefix: str = "baseline_"
) -> dict[str, Any]:
    """recall/doc_recall/MRR for the reranker's baseline arm (D25).

    Identical arithmetic to `summarise()` on `baseline_page_rank` / `baseline_doc_rank`: the
    original RRF order of the same candidate pool, so the reranked and baseline arms are compared
    on one pool, one retrieval and one set of items.
    """
    rows = list(rows)
    if not rows:
        return {}
    top_k = max(ks)
    metrics: dict[str, Any] = {}
    for k in ks:
        metrics[f"{prefix}recall@{k}"] = round(
            sum(
                1
                for row in rows
                if row.get("baseline_page_rank") is not None
                and row["baseline_page_rank"] <= k
            )
            / len(rows),
            4,
        )
        metrics[f"{prefix}doc_recall@{k}"] = round(
            sum(
                1
                for row in rows
                if row.get("baseline_doc_rank") is not None
                and row["baseline_doc_rank"] <= k
            )
            / len(rows),
            4,
        )
    metrics[f"{prefix}mrr@{top_k}"] = round(
        sum(
            1.0 / row["baseline_page_rank"]
            for row in rows
            if row.get("baseline_page_rank") is not None
            and row["baseline_page_rank"] <= top_k
        )
        / len(rows),
        4,
    )
    return metrics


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
            "answer_span_f1": 0.0,
            "answer_span_hit": 0.0,
            "answer_span_hit_answered": 0.0,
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
    span_hit_all = sum(1 for row in rows if row.get("answer_span_hit"))
    span_hit_ans = sum(1 for row in answered if row.get("answer_span_hit"))
    grounded_rate = (
        round(sum(1 for row in answered if row.get("grounded")) / len(answered), 4)
        if answered
        else 0.0
    )
    return {
        "answered": len(answered),
        "answer_coverage": round(len(answered) / len(rows), 4),
        "answer_span_f1": round(
            sum(row.get("answer_span_f1") or 0.0 for row in answered) / len(answered), 4
        ) if answered else 0.0,
        "answer_span_hit": round(span_hit_all / len(rows), 4),
        "answer_span_hit_answered": round(span_hit_ans / len(answered), 4) if answered else 0.0,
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
        elif key.startswith("drill_clause_recall_given_contract@"):
            denom = metrics.get("drill_identified", 0)
        elif key.startswith(
            (
                "drill_page_recall@",
                "drill_contract_recall@",
                "unscoped_page_recall@",
                "pool_page_recall@",
                "baseline_recall@",
                "baseline_doc_recall@",
            )
        ):
            denom = n_items
        elif key in (
            "answer_containment_answered",
            "answer_citation_correct_answered",
            "answer_span_hit_answered",
            "grounded",
            "cited_retrieved_passage",
        ):
            denom = n_answered
        elif key.startswith("span_recall_given_doc@"):
            denom = metrics.get(f"identified@{key.rsplit('@', 1)[-1]}", 0)
        elif key.startswith("span_recall_given_page@"):
            k = key.rsplit("@", 1)[-1]
            denom = round(float(metrics.get(f"recall@{k}", 0.0)) * n_items)
        elif key.startswith(("recall@", "doc_recall@", "page_or_adjacent@", "span_recall@")) or key in (
            "answer_coverage",
            "answer_containment",
            "answer_citation_correct",
            "answer_span_hit",
            "stage1_doc_recall",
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
