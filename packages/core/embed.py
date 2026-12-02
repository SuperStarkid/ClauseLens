"""Step 2b: embed every chunk offline with bge-small-en-v1.5, then load Postgres.

Embeddings are computed here and only here. The API embeds *questions* at request
time; it never embeds chunks (D7). Re-running this script replaces both the vectors
on disk and the whole `chunks` table, so the database cannot drift from the artifacts.

Usage:
    uv run python -m packages.core.embed                  # embed, then load if DATABASE_URL set
    uv run python -m packages.core.embed --no-load        # vectors only (no database yet)
    uv run python -m packages.core.embed --load-only      # push existing vectors.npy
    uv run python -m packages.core.embed --limit 50       # smoke test

Artifacts (gitignored, under data/embeddings/):
    vectors.npy     float32 [n, 384], L2-normalised, row order = chunk_ids.json
    chunk_ids.json  chunk ids in vector row order
    meta.json       model, dimension, counts, timings -- what produced these vectors
"""

from __future__ import annotations

import argparse
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

from packages.core import db, settings

REPO = Path(__file__).resolve().parents[2]
CHUNKS = REPO / "data" / "chunks" / "chunks.jsonl"
OUT_DIR = REPO / "data" / "embeddings"


def read_chunks(limit: int = 0, path: Path = CHUNKS) -> list[dict]:
    """Chunk records written by Step 2a, in file order."""
    if not path.exists():
        raise SystemExit(f"missing {path}; run `make ingest` first")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return rows[:limit] if limit else rows


def embed_chunks(rows: list[dict], model_name: str, batch_size: int) -> tuple[np.ndarray, float]:
    """Encode chunk text into normalised vectors. Returns (vectors, seconds)."""
    model = SentenceTransformer(model_name, device="cpu")
    model.max_seq_length = 512  # chunks are already <= 512 tokens; this is a belt-and-braces cap
    started = time.perf_counter()
    vectors = model.encode(
        [row["text"] for row in rows],
        batch_size=batch_size,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=True,
    )
    return vectors.astype(np.float32), time.perf_counter() - started


def save_artifacts(
    vectors: np.ndarray, rows: list[dict], meta: dict, out_dir: Path = OUT_DIR
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    np.save(out_dir / "vectors.npy", vectors)
    (out_dir / "chunk_ids.json").write_text(
        json.dumps([row["chunk_id"] for row in rows], indent=0) + "\n", encoding="utf-8"
    )
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def load_artifacts(
    chunks_path: Path = CHUNKS, out_dir: Path = OUT_DIR
) -> tuple[np.ndarray, list[dict]]:
    """Read vectors.npy + chunk_ids.json and re-attach the chunk rows."""
    vectors = np.load(out_dir / "vectors.npy")
    ids = json.loads((out_dir / "chunk_ids.json").read_text(encoding="utf-8"))
    by_id = {row["chunk_id"]: row for row in read_chunks(path=chunks_path)}
    missing = [chunk_id for chunk_id in ids if chunk_id not in by_id]
    if missing:
        raise SystemExit(
            f"{len(missing)} chunk id(s) in vectors.npy no longer exist in chunks.jsonl "
            f"(first: {missing[0]}); re-run without --load-only"
        )
    return vectors, [by_id[chunk_id] for chunk_id in ids]


def load_into_postgres(
    vectors: np.ndarray,
    rows: list[dict],
    meta: dict,
    table: str = "chunks",
    chunks_path: Path = CHUNKS,
) -> int:
    """Create the schema if needed, then replace the target chunk table wholesale."""
    db._check_meta_matches(meta, rows, chunks_path)
    conn = db.connect()
    try:
        db.init_schema(conn)
        payload = [
            {
                "chunk_id": row["chunk_id"],
                "doc_id": row["doc_id"],
                "page": row["page"],
                "chunk_index": row["chunk_index"],
                "text": row["text"],
                "word_pieces": row["word_pieces"],
                "token_count": row["tokens"],
                "embedding": vectors[index],
            }
            for index, row in enumerate(rows)
        ]
        written = db.replace_chunks(conn, payload, table=table)
        db.set_corpus_meta(conn, table, meta)
        return written
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Embed chunks offline and load Postgres")
    parser.add_argument("--batch", type=int, default=32, help="encode batch size")
    parser.add_argument("--limit", type=int, default=0, help="only first N chunks (smoke test)")
    parser.add_argument("--no-load", action="store_true", help="write vectors only")
    parser.add_argument("--load-only", action="store_true", help="reuse vectors.npy")
    parser.add_argument(
        "--chunks",
        default=str(CHUNKS),
        help="chunk jsonl to embed (default data/chunks/chunks.jsonl); a second window size has "
        "its own file (D27)",
    )
    parser.add_argument(
        "--out-dir", default=str(OUT_DIR), help="embedding artifact directory (default data/embeddings)"
    )
    parser.add_argument(
        "--table", default="chunks", help="Postgres chunk table to load (chunks | chunks_clause)"
    )
    parser.add_argument(
        "--sync-meta",
        action="store_true",
        help="write this corpus's provenance from <out-dir>/meta.json, without embedding or loading",
    )
    args = parser.parse_args(argv)

    load_dotenv()
    if args.sync_meta:
        meta_path = Path(args.out_dir) / "meta.json"
        if not meta_path.exists():
            raise SystemExit(f"missing {meta_path}; run without --sync-meta first")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        conn = db.connect()
        try:
            db.set_corpus_meta(conn, args.table, meta)
        finally:
            conn.close()
        print(f"wrote {args.table} provenance to corpus_meta from {meta_path}")
        return 0

    model_name = settings.embed_model()
    chunks_path = Path(args.chunks)
    out_dir = Path(args.out_dir)
    rows = read_chunks(args.limit, path=chunks_path)

    if args.load_only:
        vectors, rows = load_artifacts(chunks_path=chunks_path, out_dir=out_dir)
        meta_path = out_dir / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        seconds = float(meta.get("encode_seconds", 0.0))
    else:
        vectors, seconds = embed_chunks(rows, model_name, args.batch)

    if vectors.ndim != 2 or vectors.shape[1] != db.DIM:
        raise SystemExit(f"expected vectors shaped [n, {db.DIM}], got {vectors.shape}")
    if vectors.shape[0] != len(rows):
        raise SystemExit(f"row mismatch: {vectors.shape[0]} vectors for {len(rows)} chunks")
    norms = np.linalg.norm(vectors, axis=1)
    if not np.allclose(norms, 1.0, atol=1e-3):
        raise SystemExit(f"vectors are not L2-normalised (norm range {norms.min():.4f}-{norms.max():.4f})")

    meta = {
        "embedding_model": model_name,
        "dimension": int(vectors.shape[1]),
        "chunks": len(rows),
        "normalised": True,
        "chunk_source": db._relative(chunks_path),
        "chunk_tokens_total": sum(row["tokens"] for row in rows),
        "encode_seconds": round(seconds, 1),
        "chunks_per_second": round(len(rows) / seconds, 1) if seconds else None,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    if not args.load_only:
        save_artifacts(vectors, rows, meta, out_dir=out_dir)
    print(
        f"\nembedded {len(rows)} chunks x {vectors.shape[1]}d in {seconds:.1f}s "
        f"({meta['chunks_per_second']}/s) with {model_name}"
    )

    if args.no_load or not (os.environ.get("DATABASE_URL") or "").strip():
        print(
            f"DATABASE_URL not set (or --no-load): vectors written to {out_dir}. Load later with:\n"
            "  uv run python -m packages.core.embed --load-only"
        )
        return 0

    written = load_into_postgres(vectors, rows, meta, table=args.table, chunks_path=chunks_path)
    print(f"loaded {written} chunks into {args.table} (schema applied if missing)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
