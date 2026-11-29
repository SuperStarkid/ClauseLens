"""Retrieval over the chunk corpus: dense, lexical, or hybrid (default).

`retrieve()` defaults to hybrid (D19): reciprocal rank fusion of bge cosine similarity
and Postgres full-text search. Dense remains the Week-1 ablation; lexical isolates the
lexical signal. The one non-obvious decision is bge's documented query instruction (D12):
bge-small-en-v1.5 is trained for short-query-to-passage retrieval and expects an
instruction prefix on the *question* only. Chunks were embedded without it, so the
asymmetry is intentional.

Usage:
    uv run python -m packages.core.retrieve "what law governs this agreement?"
    uv run python -m packages.core.retrieve "..." --debug --k 8
    uv run python -m packages.core.retrieve "..." --json
"""

from __future__ import annotations

import argparse
import json
import textwrap
from functools import lru_cache
from typing import Any

from packages.core import db, settings

QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
DEFAULT_K = 8
RRF_K = 60  # reciprocal rank fusion constant; standard default
POOL = 50  # candidates pulled from each signal before fusion


@lru_cache(maxsize=1)
def _model():
    """Load the embedder once per process; it is the same model that built the index."""
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(settings.embed_model(), device="cpu")
    model.max_seq_length = 512
    return model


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
) -> list[dict[str, Any]]:
    """Top-k chunks for `question`. Pass `conn` to reuse a connection (API path).

    `retriever` selects the signal: "dense" (bge cosine, the Week-1 baseline),
    "lexical" (Postgres full-text tsvector/tsquery) or "hybrid" (RRF fusion of the
    two). Default is "hybrid" (D19): it is the measured best at the product's
    default k=8. Pass "dense" for the Week-1 ablation or "lexical" to isolate the
    lexical signal.

    When `doc_id` is given, retrieval is restricted to that document (scoped mode),
    isolating chunk-level retrieval from contract identification.
    """
    if retriever not in ("dense", "lexical", "hybrid"):
        raise ValueError(f"unknown retriever: {retriever!r}")
    own_connection = conn is None
    conn = conn or db.connect()
    try:
        if retriever == "dense":
            return db.search(conn, embed_query(question), k, doc_id=doc_id)
        if retriever == "lexical":
            return db.lexical_search(conn, question, k, doc_id=doc_id)
        # hybrid: pull a wider candidate pool from each signal, then fuse by RRF.
        pool = max(k, POOL)
        dense_hits = db.search(conn, embed_query(question), pool, doc_id=doc_id)
        lex_hits = db.lexical_search(conn, question, pool, doc_id=doc_id)
        return _rrf_fuse(dense_hits, lex_hits, k)
    finally:
        if own_connection:
            conn.close()


def _rrf_fuse(
    dense_hits: list[dict[str, Any]],
    lex_hits: list[dict[str, Any]],
    k: int,
) -> list[dict[str, Any]]:
    """Reciprocal rank fusion of two ranked lists, returning the top-k rows."""
    scores: dict[str, float] = {}
    rows: dict[str, dict[str, Any]] = {}
    for rank, hit in enumerate(dense_hits, start=1):
        scores[hit["chunk_id"]] = scores.get(hit["chunk_id"], 0.0) + 1.0 / (RRF_K + rank)
        rows[hit["chunk_id"]] = hit
    for rank, hit in enumerate(lex_hits, start=1):
        scores[hit["chunk_id"]] = scores.get(hit["chunk_id"], 0.0) + 1.0 / (RRF_K + rank)
        rows.setdefault(hit["chunk_id"], hit)
    ordered = sorted(scores, key=lambda cid: scores[cid], reverse=True)[:k]
    out: list[dict[str, Any]] = []
    for cid in ordered:
        row = dict(rows[cid])
        row["score"] = round(scores[cid], 6)
        out.append(row)
    return out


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
    parser.add_argument("--debug", action="store_true", help="print doc/page/score/preview")
    parser.add_argument("--json", action="store_true", help="print raw JSON instead")
    parser.add_argument("--preview", type=int, default=200, help="characters of each chunk to show")
    args = parser.parse_args(argv)

    hits = retrieve(args.question, k=args.k, retriever=args.retriever)
    if args.json:
        print(json.dumps(hits, indent=2, ensure_ascii=False))
    else:
        _print_hits(args.question, hits, args.preview)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
