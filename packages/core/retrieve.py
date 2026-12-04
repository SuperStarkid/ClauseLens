"""Retrieval over the chunk corpus: dense, lexical, or hybrid (default).

`retrieve()` defaults to hybrid (D19): reciprocal rank fusion of bge cosine similarity
and Postgres full-text search. Dense remains the Week-1 ablation; lexical isolates the
lexical signal. The one non-obvious decision is bge's documented query instruction (D12):
bge-small-en-v1.5 is trained for short-query-to-passage retrieval and expects an
instruction prefix on the *question* only. Chunks were embedded without it, so the
asymmetry is intentional.

Pass `candidate_docs=N` for the two-stage path (D21): stage one ranks *contracts* (mean of
each document's best chunk similarities fused with whole-document full-text rank), stage two
ranks chunks only inside the resulting candidate set. The gold questions name no contract, so
contract identification is the binding ceiling on page recall (D17); the two-stage path
attacks that ceiling directly and records the stage-one rank per item so the two stages can
be told apart in a run file.

Usage:
    uv run python -m packages.core.retrieve "what law governs this agreement?"
    uv run python -m packages.core.retrieve "..." --debug --k 8
    uv run python -m packages.core.retrieve "..." --json
    uv run python -m packages.core.retrieve "..." --candidate-docs 20
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
import time
from collections.abc import Sequence
from functools import lru_cache
from typing import Any

from packages.core import db, settings

QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
# D27: clause-level chunks (160-token windows) are the retrieval corpus, and 40 slots is the
# smallest depth within one item of the best measured page recall inside the 10,000-token budget
# (16/30 at 6,164 tokens against 17/30 at 60 slots). The page-window corpus stays loaded as
# `chunks`, and every older number stays reproducible with `--chunk-table chunks`.
DEFAULT_CHUNK_TABLE = "chunks_clause"
DEFAULT_K = 40
RRF_K = 60  # reciprocal rank fusion constant; standard default
POOL = 50  # candidates pulled from each signal before fusion
DOC_POOL = 50  # contracts ranked in stage one before the candidate cutoff
DOC_CHUNKS = 5  # chunks per document averaged into its stage-one dense score
DEFAULT_CANDIDATE_DOCS = 20  # fixture of the 50-contract corpus; see D21
RERANK_MODEL = "BAAI/bge-reranker-base"  # cross-encoder, CPU, 512 tokens; see D25
RERANK_POOL = 50  # hybrid candidates reordered by the cross-encoder (the default hybrid pool)


@lru_cache(maxsize=1)
def _model():
    """Load the embedder once per process; it is the same model that built the index."""
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(settings.embed_model(), device="cpu")
    model.max_seq_length = 512
    return model


@lru_cache(maxsize=1)
def _reranker():
    """Load the cross-encoder reranker once per process (D25).

    A cross-encoder scores (question, passage) pairs jointly, which is the signal reciprocal
    rank fusion does not have. It only reorders the candidates it is given: D25 pre-registers
    that it never adds or drops one, so `pool_page_recall@N` stays the ceiling on its rates.
    """
    from sentence_transformers import CrossEncoder

    return CrossEncoder(RERANK_MODEL, max_length=512, device="cpu")


def warm() -> None:
    """Load the embedder now instead of inside the first query.

    The API calls this at startup so a reported latency does not hide a ~10 s model
    load, and so the first real request is not 100x slower than the rest.
    """
    _model()


def embed_query(question: str) -> list[float]:
    """Question -> normalised query vector, with the bge retrieval instruction."""
    return _model().encode(QUERY_PREFIX + question.strip(), normalize_embeddings=True).tolist()


def retrieve(
    question: str,
    k: int = DEFAULT_K,
    conn=None,
    retriever: str = "hybrid",
    doc_id: str | None = None,
    candidate_docs: int | None = None,
    pool: int | None = None,
    table: str = DEFAULT_CHUNK_TABLE,
) -> list[dict[str, Any]]:
    """Top-k chunks for `question`. Pass `conn` to reuse a connection (API path).

    `retriever` selects the signal: "dense" (bge cosine, the Week-1 baseline),
    "lexical" (Postgres full-text tsvector/tsquery) or "hybrid" (RRF fusion of the
    two). Default is "hybrid" (D19): it is the measured best at the product's
    default k=8. Pass "dense" for the Week-1 ablation or "lexical" to isolate the
    lexical signal.

    When `doc_id` is given, retrieval is restricted to that document (scoped mode),
    isolating chunk-level retrieval from contract identification.

    When `candidate_docs` is given, stage one ranks contracts and stage two retrieves
    chunks only inside the top `candidate_docs` contracts (D21). It is ignored when
    `doc_id` already scopes the search, since the contract is known.

    `pool` overrides how deep each signal is pulled before RRF fusion (default
    `max(k, POOL)`). Fixing it above `k` holds the fused ordering constant while the
    truncation point moves, which is what makes the depth curve prefix-consistent (D26).
    """
    if retriever not in ("dense", "lexical", "hybrid"):
        raise ValueError(f"unknown retriever: {retriever!r}")
    if candidate_docs is not None and candidate_docs <= 0:
        raise ValueError(f"candidate_docs must be positive, got {candidate_docs}")
    own_connection = conn is None
    conn = conn or db.connect()
    try:
        if candidate_docs is not None and doc_id is None:
            doc_id = identify_contracts(question, conn=conn, limit=candidate_docs, table=table)
        return _rank_chunks(question, conn, k, retriever, doc_id, pool=pool, table=table)
    finally:
        if own_connection:
            conn.close()



def rerank_hits(
    question: str, hits: list[dict[str, Any]], k: int | None = None
) -> list[dict[str, Any]]:
    """Reorder `hits` by cross-encoder score; the set of rows is unchanged (D25).

    Each row keeps its RRF `score` and gains `rerank_score`, so a run file shows both orders
    rather than flattening them into one number. Returns all rows when `k` is None, which is what
    makes a single reorder usable for several truncation points at once: a global reordering
    truncated at 8 equals reranking then asking for 8.
    """
    if not hits:
        return []
    scores = _reranker().predict(
        [(question, hit["text"]) for hit in hits], batch_size=16, show_progress_bar=False
    )
    ordered = [
        {**hit, "rerank_score": float(score)} for hit, score in zip(hits, scores, strict=True)
    ]
    ordered.sort(key=lambda row: row["rerank_score"], reverse=True)
    return ordered[:k] if k is not None else ordered


def retrieve_reranked(
    question: str,
    k: int = DEFAULT_K,
    conn=None,
    retriever: str = "hybrid",
    doc_id: str | list[str] | None = None,
    pool: int = RERANK_POOL,
    table: str = DEFAULT_CHUNK_TABLE,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], float]:
    """Hybrid candidates -> cross-encoder reorder -> top k (D25).

    Returns ``(reranked_hits, pool, rerank_ms)``. `pool` is the same candidate rows in their
    original order, which is the baseline arm of the pre-registered comparison: one retrieval,
    two orderings, so the two arms cannot differ in membership.
    """
    own_connection = conn is None
    conn = conn or db.connect()
    try:
        candidates = _rank_chunks(question, conn, max(k, pool), retriever, doc_id, table=table)
    finally:
        if own_connection:
            conn.close()
    started = time.perf_counter()
    reranked = rerank_hits(question, candidates, k)
    return reranked, candidates, round((time.perf_counter() - started) * 1000, 1)


def _rank_chunks(
    question: str,
    conn: Any,
    k: int,
    retriever: str,
    doc_id: str | list[str] | None,
    pool: int | None = None,
    table: str = DEFAULT_CHUNK_TABLE,
) -> list[dict[str, Any]]:
    """Chunk-level retrieval restricted to `doc_id` (one contract, or a candidate set).

    `pool` is the per-signal candidate depth for the hybrid fusion; `None` keeps the default
    `max(k, POOL)` and therefore the behaviour of every run before D26.
    """
    if retriever == "dense":
        return db.search(conn, embed_query(question), k, doc_id=doc_id, table=table)
    if retriever == "lexical":
        return db.lexical_search(conn, question, k, doc_id=doc_id, table=table)
    # hybrid: pull a wider candidate pool from each signal, then fuse by RRF.
    depth = max(k, POOL) if pool is None else max(k, pool)
    dense_hits = db.search(conn, embed_query(question), depth, doc_id=doc_id, table=table)
    lex_hits = db.lexical_search(conn, question, depth, doc_id=doc_id, table=table)
    return _rrf_fuse(dense_hits, lex_hits, k)


def identify_contracts(
    question: str,
    conn: Any = None,
    limit: int = DEFAULT_CANDIDATE_DOCS,
    table: str = DEFAULT_CHUNK_TABLE,
) -> list[str]:
    """Stage one: contracts ranked for this question, best first (D21).

    Two document-level signals, fused by the same RRF as chunk retrieval: the mean cosine of
    each contract's best `DOC_CHUNKS` chunks (what the document is about) and ts_rank over the
    whole document text (length-normalised lexical match). Document-level scores are much
    steadier than a single chunk's, which is why stage one can rank contracts more reliably
    than the top-8 chunk list does.
    """
    own_connection = conn is None
    conn = conn or db.connect()
    try:
        dense = db.document_dense_scores(
            conn, embed_query(question), top_chunks=DOC_CHUNKS, limit=DOC_POOL, table=table
        )
        lexical = db.document_lexical_scores(conn, question, limit=DOC_POOL, table=table)
    finally:
        if own_connection:
            conn.close()
    return _rrf_order([[doc for doc, _ in dense], [doc for doc, _ in lexical]], limit)


def drill_candidates(
    question: str,
    conn: Any,
    candidates: Sequence[str],
    per_contract: int,
    retriever: str = "hybrid",
    table: str = DEFAULT_CHUNK_TABLE,
    pool: int | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Per-contract top chunks for the D23 drill-down, keyed by contract.

    Each list is exactly what `retrieve(question, k=per_contract, doc_id=contract)` returns: the
    dense and lexical rankings are pulled `POOL` deep per contract and fused by RRF in the same
    order, but in two window queries instead of two per contract. The shortcut changes how many
    round trips produce the rows, never which rows they are, which is why `run_drilldown` verifies
    it against the per-contract path before the metric is published.
    """
    if retriever == "dense":
        rows = db.candidate_dense_ranked(
            conn, embed_query(question), candidates, per_contract, table=table
        )
        return _group_by_doc(rows, per_contract)
    if retriever == "lexical":
        rows = db.candidate_lexical_ranked(conn, question, candidates, per_contract, table=table)
        return _group_by_doc(rows, per_contract)
    depth = POOL if pool is None else max(per_contract, pool)
    dense = db.candidate_dense_ranked(conn, embed_query(question), candidates, depth, table=table)
    lexical = db.candidate_lexical_ranked(conn, question, candidates, depth, table=table)
    by_doc_dense = _group_by_doc(dense, depth)
    by_doc_lexical = _group_by_doc(lexical, depth)
    return {
        doc: _rrf_fuse(by_doc_dense.get(doc, []), by_doc_lexical.get(doc, []), per_contract)
        for doc in candidates
    }


def retrieve_normalised(
    question: str,
    candidates: Sequence[str],
    k: int = DEFAULT_K,
    conn=None,
    table: str = DEFAULT_CHUNK_TABLE,
    depth: int = POOL,
) -> list[dict[str, Any]]:
    """Stage two: per-contract normalised magnitudes, then one pooled sort (D42).

    RRF compares ranks, which are not comparable across contracts; D41 showed that raw `ts_rank`
    is not comparable either, because it concentrates the budget on the few contracts whose scale
    is highest. This normalises each signal to 0-1 *inside the contract it came from* and averages
    the two, so every contract's best chunk scores the same on each signal and the pooled sort
    trades contracts against each other on evidence rather than on scale.

    `depth` is the per-contract candidate depth; `depth x len(candidates)` must stay within
    pgvector's 1000-row `hnsw.ef_search` ceiling (20 candidates allow 50).
    """
    own_connection = conn is None
    conn = conn or db.connect()
    try:
        dense = db.candidate_dense_ranked(
            conn, embed_query(question), candidates, depth, table=table
        )
        lexical = db.candidate_lexical_ranked(conn, question, candidates, depth, table=table)
        hits = _normalise_per_contract(dense, lexical)[:k]
        texts = db.chunk_texts_with_counts(conn, [hit["chunk_id"] for hit in hits], table=table)
    finally:
        if own_connection:
            conn.close()
    return [
        {**hit, **texts.get(hit["chunk_id"], {"text": "", "token_count": 0})} for hit in hits
    ]


def _normalise_per_contract(
    dense_rows: Sequence[dict[str, Any]],
    lexical_rows: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Union of two per-contract rankings, scored on a per-contract 0-1 scale (D42).

    Each signal is min-max normalised within the contract the row came from, so a contract's best
    chunk scores 1.0 whatever its absolute value and its worst 0.0. `score` is the mean of the two
    normalised values; a row missing from one ranking counts 0.0 on that signal, which is what a
    contract with no lexical match gets anyway. Ties break on raw dense score, then raw lexical
    score, then chunk id, so the order is total and reproducible.

    A contract whose drilled chunks all score the same gets 1.0 for each (no spread to normalise),
    so degenerate contracts take their place at the top of that signal rather than being dropped.
    """

    def unit(rows: Sequence[dict[str, Any]]) -> dict[str, float]:
        by_doc: dict[str, list[float]] = {}
        for row in rows:
            by_doc.setdefault(row["doc_id"], []).append(float(row["score"]))
        bounds = {doc: (min(values), max(values)) for doc, values in by_doc.items()}
        scaled: dict[str, float] = {}
        for row in rows:
            low, high = bounds[row["doc_id"]]
            span = high - low
            scaled[row["chunk_id"]] = 1.0 if span == 0 else (float(row["score"]) - low) / span
        return scaled

    dense_unit = unit(dense_rows)
    lexical_unit = unit(lexical_rows)
    raw_dense = {row["chunk_id"]: float(row["score"]) for row in dense_rows}
    raw_lexical = {row["chunk_id"]: float(row["score"]) for row in lexical_rows}
    rows: dict[str, dict[str, Any]] = {}
    for row in (*dense_rows, *lexical_rows):
        rows.setdefault(
            row["chunk_id"],
            {
                "chunk_id": row["chunk_id"],
                "doc_id": row["doc_id"],
                "page": row["page"],
                "chunk_index": row["chunk_index"],
                "score": 0.0,
            },
        )
    for chunk_id, row in rows.items():
        row["score"] = round(
            0.5 * dense_unit.get(chunk_id, 0.0) + 0.5 * lexical_unit.get(chunk_id, 0.0), 6
        )
    return sorted(
        rows.values(),
        key=lambda row: (
            -row["score"],
            -raw_dense.get(row["chunk_id"], 0.0),
            -raw_lexical.get(row["chunk_id"], 0.0),
            row["chunk_id"],
        ),
    )


def _group_by_doc(rows: Sequence[dict[str, Any]], limit: int) -> dict[str, list[dict[str, Any]]]:
    """Group ranked rows by document, in rank order, keeping at most `limit` per document."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(rows, key=lambda row: (row["doc_id"], row["rn"])):
        group = grouped.setdefault(row["doc_id"], [])
        if len(group) < limit:
            group.append({
                "chunk_id": row["chunk_id"],
                "doc_id": row["doc_id"],
                "page": row["page"],
                "chunk_index": row["chunk_index"],
                "score": row["score"],
            })
    return grouped


def _rrf_scores(rankings: Sequence[Sequence[str]]) -> dict[str, float]:
    """Summed reciprocal-rank score for every key appearing in any ranking."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank)
    return scores


def _rrf_order(rankings: Sequence[Sequence[str]], limit: int) -> list[str]:
    """Reciprocal rank fusion over key-only rankings, returning at most `limit` keys."""
    scores = _rrf_scores(rankings)
    return sorted(scores, key=lambda key: scores[key], reverse=True)[:limit]


def _rrf_fuse(
    dense_hits: list[dict[str, Any]],
    lex_hits: list[dict[str, Any]],
    k: int,
) -> list[dict[str, Any]]:
    """Reciprocal rank fusion of two ranked lists, returning the top-k rows."""
    rows: dict[str, dict[str, Any]] = {}
    for hit in (*dense_hits, *lex_hits):
        rows.setdefault(hit["chunk_id"], hit)
    scores = _rrf_scores(
        [[hit["chunk_id"] for hit in dense_hits], [hit["chunk_id"] for hit in lex_hits]]
    )
    ordered = sorted(scores, key=lambda cid: scores[cid], reverse=True)[:k]
    return [{**rows[cid], "chunk_id": cid, "score": round(scores[cid], 6)} for cid in ordered]


def _print_hits(question: str, hits: list[dict[str, Any]], preview: int = 200) -> None:
    print(f"\n{len(hits)} hit(s) for: {question!r}")
    for rank, hit in enumerate(hits, start=1):
        text = " ".join(hit["text"].split())
        print(
            f"\n{rank}. {hit['doc_id']}  p{hit['page']}  c{hit['chunk_index']}  "
            f"score={hit['score']:.4f}  tokens={hit['token_count']}"
        )
        print(textwrap.fill(text[:preview] + ("..." if len(text) > preview else ""), 100))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Retrieval over contract chunks")
    parser.add_argument("question", help="natural-language question")
    parser.add_argument("--k", type=int, default=DEFAULT_K, help="chunks to return")
    parser.add_argument(
        "--retriever",
        choices=("dense", "lexical", "hybrid"),
        default="hybrid",
        help="retrieval signal to use (default: hybrid, D19)",
    )
    parser.add_argument(
        "--candidate-docs",
        type=int,
        default=None,
        metavar="N",
        help="two-stage retrieval: rank contracts first, then chunks inside the top N (D21)",
    )
    parser.add_argument("--debug", action="store_true", help="print doc/page/score/preview")
    parser.add_argument("--json", action="store_true", help="print raw JSON instead")
    parser.add_argument("--preview", type=int, default=200, help="characters of each chunk to show")
    args = parser.parse_args(argv)

    hits = retrieve(
        args.question, k=args.k, retriever=args.retriever, candidate_docs=args.candidate_docs
    )
    # A redirected stdout on Windows defaults to the console code page, which cannot encode every
    # character in the extracted contract text and raises part-way through the output.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.json:
        print(json.dumps(hits, indent=2, ensure_ascii=False))
    else:
        _print_hits(args.question, hits, args.preview)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
