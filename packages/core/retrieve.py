"""Dense-only retrieval: embed the question, take the top-k chunks by cosine distance.

Deliberately naive -- no BM25, no hybrid fusion, no reranking, no metadata filters, no
query rewriting. That is the baseline Step 4 measures, so adding any of those here
would make the published numbers un-reproducible.

The one non-obvious decision is bge's documented query instruction (D12): bge-small-en-v1.5
is trained for short-query-to-passage retrieval and expects an instruction prefix on the
*question* only. Chunks were embedded without it, so the asymmetry is intentional.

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
    question: str, k: int = DEFAULT_K, conn=None
) -> list[dict[str, Any]]:
    """Top-k chunks for `question`. Pass `conn` to reuse a connection (API path)."""
    own_connection = conn is None
    conn = conn or db.connect()
    try:
        return db.search(conn, embed_query(question), k)
    finally:
        if own_connection:
            conn.close()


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
    parser = argparse.ArgumentParser(description="Dense retrieval over contract chunks")
    parser.add_argument("question", help="natural-language question")
    parser.add_argument("--k", type=int, default=DEFAULT_K, help="chunks to return")
    parser.add_argument("--debug", action="store_true", help="print doc/page/score/preview")
    parser.add_argument("--json", action="store_true", help="print raw JSON instead")
    parser.add_argument("--preview", type=int, default=200, help="characters of each chunk to show")
    args = parser.parse_args(argv)

    hits = retrieve(args.question, k=args.k)
    if args.json:
        print(json.dumps(hits, indent=2, ensure_ascii=False))
    else:
        _print_hits(args.question, hits, args.preview)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
