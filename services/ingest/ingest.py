"""Step 2a: staged PDFs -> data/chunks/chunks.jsonl. No database, no torch.

Reads data/raw/corpus.json (written by datasets/fetch_cuad.py), extracts pages with
extract.py, chunks with chunk.py, and writes one JSON object per chunk plus a stats
file. Loading into Postgres is Step 2b (packages/core/db.py) so this step can be
run, inspected and re-run without a database.

Windows are cut so no chunk exceeds the embedder's token limit; chunk.py re-measures
every chunk and raises rather than writing an oversized one. Stats are reported in
tokens (what the embedder sees) with word pieces kept as a secondary figure.

Stats printed here are corpus statistics, NOT eval metrics, and must not be pasted
into docs/results.md as results.

Usage: uv run python -m services.ingest.ingest [--max-tokens 512] [--overlap 50] [--min 50]
"""

from __future__ import annotations

import argparse
import json
import statistics
from dataclasses import asdict
from pathlib import Path

from services.ingest import tokens
from services.ingest.chunk import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_MIN,
    DEFAULT_OVERLAP,
    apply_min_size,
    chunk_document,
    chunk_pages_across_breaks,
)
from services.ingest.extract import read_pages

REPO = Path(__file__).resolve().parents[2]
CORPUS = REPO / "data" / "raw" / "corpus.json"
OUT_DIR = REPO / "data" / "chunks"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS, help="hard chunk ceiling")
    parser.add_argument("--overlap", type=int, default=DEFAULT_OVERLAP, help="shared tokens")
    parser.add_argument("--min", type=int, default=DEFAULT_MIN, help="drop multi-chunk-page windows below this")
    parser.add_argument("--embed-model", default=tokens.DEFAULT_MODEL, help="tokenizer source")
    parser.add_argument("--limit", type=int, default=0, help="process only first N docs (debug)")
    parser.add_argument(
        "--cross-pages",
        action="store_true",
        help="cut each document as one stream so a window may span a page break (D35); the page "
        "column then names the page of the window's first word",
    )
    parser.add_argument(
        "--out",
        default="chunks.jsonl",
        help="output file under data/chunks/ (default chunks.jsonl; a second window size writes "
        "its own file and stats beside it, D27)",
    )
    args = parser.parse_args()

    if not CORPUS.exists():
        raise SystemExit(f"missing {CORPUS.relative_to(REPO)}; run `make fetch` first")

    docs = json.loads(CORPUS.read_text(encoding="utf-8"))
    if args.limit:
        docs = docs[: args.limit]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / args.out
    stats_path = OUT_DIR / (
        "ingest-stats.json" if args.out == "chunks.jsonl" else f"{Path(args.out).stem}-stats.json"
    )

    total_pages = 0
    empty_pages = 0
    pages_lost = 0
    pages_without_start = 0
    raw_chunks = 0
    word_sizes: list[int] = []
    token_sizes: list[int] = []
    per_doc: dict[str, int] = {}

    with out_path.open("w", encoding="utf-8", newline="\n") as handle:
        for i, doc in enumerate(docs, start=1):
            pages = read_pages(REPO / "data" / "raw" / doc["file"])
            total_pages += len(pages)
            empty_pages += sum(1 for page in pages if not page.text)

            page_texts = [(page.number, page.text) for page in pages]
            all_chunks = (
                chunk_pages_across_breaks(
                    doc["doc_id"],
                    page_texts,
                    max_tokens=args.max_tokens,
                    overlap=args.overlap,
                    model=args.embed_model,
                )
                if args.cross_pages
                else chunk_document(
                    doc["doc_id"],
                    page_texts,
                    max_tokens=args.max_tokens,
                    overlap=args.overlap,
                    model=args.embed_model,
                )
            )
            kept, dropped = apply_min_size(all_chunks, args.min, by_page=not args.cross_pages)
            raw_chunks += len(all_chunks)
            per_doc[doc["doc_id"]] = len(kept)

            if args.cross_pages:
                # `page` is the window's first page, so a page that begins inside a window has no
                # chunk filed under it although its text is in the index. Count those separately
                # instead of calling them lost.
                pages_without_start += len(
                    {page.number for page in pages} - {chunk.page for chunk in kept}
                )
            else:
                # Should stay 0 now that single-chunk pages are exempt; kept as a guard.
                kept_pages = {chunk.page for chunk in kept}
                pages_lost += len({chunk.page for chunk in dropped} - kept_pages)

            for chunk in kept:
                handle.write(json.dumps(asdict(chunk), ensure_ascii=False) + "\n")
                word_sizes.append(chunk.word_pieces)
                token_sizes.append(chunk.tokens)

            print(
                f"  [{i:2d}/{len(docs)}] {doc['doc_id'][:46]:46s} pages={len(pages):3d} "
                f"kept={len(kept):4d} dropped={len(dropped):3d}"
            )

    over_budget = [t for t in token_sizes if t > args.max_tokens]
    stats = {
        "documents": len(docs),
        "pages": total_pages,
        "empty_pages": empty_pages,
        "window_max_tokens": args.max_tokens,
        "window_overlap_tokens": args.overlap,
        "windows_cross_pages": args.cross_pages,
        "min_word_pieces": args.min,
        "min_size_exempts_single_chunk_pages": True,
        "chunks_before_min_size": raw_chunks,
        "chunks_dropped_below_min": raw_chunks - len(word_sizes),
        "chunks_kept": len(word_sizes),
        "min_size_group": "page",
        "pages_lost_to_min_size": pages_lost,
        "pages_with_chunks": total_pages - pages_lost - empty_pages,
        "tokens_total": sum(token_sizes),
        "tokens_min": min(token_sizes) if token_sizes else 0,
        "tokens_median": statistics.median(token_sizes) if token_sizes else 0,
        "tokens_max": max(token_sizes) if token_sizes else 0,
        "chunks_at_token_ceiling": sum(1 for t in token_sizes if t >= args.max_tokens - 2),
        "chunks_over_token_ceiling": len(over_budget),
        "tokens_never_embedded": sum(t - args.max_tokens for t in over_budget),
        "word_pieces_total": sum(word_sizes),
        "word_pieces_min": min(word_sizes) if word_sizes else 0,
        "word_pieces_median": statistics.median(word_sizes) if word_sizes else 0,
        "word_pieces_max": max(word_sizes) if word_sizes else 0,
        "tokens_per_word_piece": (
            round(sum(token_sizes) / sum(word_sizes), 3) if word_sizes else 0
        ),
        "tokenizer": args.embed_model,
        "chunks_per_doc_min": min(per_doc.values()) if per_doc else 0,
        "chunks_per_doc_max": max(per_doc.values()) if per_doc else 0,
    }
    if args.cross_pages:
        # A page that begins inside a window keeps its text in the index but cannot be cited as a
        # start, and a floor applied per document cannot remove a single page. Page-loss counts
        # have no meaning here, so this mode reports page starts and leaves those fields empty.
        stats.update(
            {
                "min_size_group": "document",
                "pages_lost_to_min_size": None,
                "pages_with_chunks": None,
                "pages_without_chunk_start": pages_without_start,
                "pages_without_chunk_start_note": (
                    "pages whose text begins inside a window that started on an earlier page: the "
                    "text is indexed under that earlier page, so no hit cites them as a start"
                ),
            }
        )

    stats_path.write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")

    print(f"\nwrote {out_path.relative_to(REPO)}")
    for key, value in stats.items():
        print(f"  {key}: {value}")
    if stats["pages_lost_to_min_size"]:
        print(f"  NOTE: {stats['pages_lost_to_min_size']} page(s) became unretrievable.")
    if stats["chunks_over_token_ceiling"]:
        print(f"  WARNING: {stats['chunks_over_token_ceiling']} chunk(s) exceed the ceiling.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
