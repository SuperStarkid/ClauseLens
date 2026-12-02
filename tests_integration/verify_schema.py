"""AC-B1, AC-B2, AC-B3: schema, provenance, and embedding checks. Read-only.

Run: uv run python -m tests_integration.verify_schema
Exit status is 0 only when every check passes. Each sub-check prints its result,
so a failure identifies the exact condition that did not hold.
"""

from __future__ import annotations

import sys

from packages.core import db

EXPECTED_MODEL = "BAAI/bge-small-en-v1.5"


def _one(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()


def check_b1(conn) -> bool:
    print("AC-B1 (FR-4): pgvector schema")
    col = _one(
        conn,
        "select udt_name from information_schema.columns"
        " where table_name = 'chunks' and column_name = 'embedding'",
    )
    ok_col = bool(col) and col[0] == "vector"
    print(f"  embedding column type: {col[0] if col else None!r} -> {'PASS' if ok_col else 'FAIL'}")

    index = _one(
        conn, "select indexdef from pg_indexes where indexname = 'chunks_embedding_idx'"
    )
    definition = index[0] if index else ""
    ok_hnsw = "hnsw" in definition
    ok_ops = "vector_cosine_ops" in definition
    print(f"  index is hnsw: {ok_hnsw} -> {'PASS' if ok_hnsw else 'FAIL'}")
    print(f"  index uses vector_cosine_ops: {ok_ops} -> {'PASS' if ok_ops else 'FAIL'}")

    tables = {
        row[0]
        for row in conn.execute(
            "select tablename from pg_tables where schemaname = 'public'"
            " and tablename in ('chunks', 'chunks_clause', 'corpus_meta')"
        )
    }
    ok_tables = tables == {"chunks", "chunks_clause", "corpus_meta"}
    print(f"  tables present: {sorted(tables)} -> {'PASS' if ok_tables else 'FAIL'}")

    ok = ok_col and ok_hnsw and ok_ops and ok_tables
    print(f"  AC-B1: {'PASS' if ok else 'FAIL'}\n")
    return ok


def check_b2(conn) -> bool:
    print("AC-B2 (FR-5): corpus_meta provenance")
    meta = dict(conn.execute("select key, value from corpus_meta").fetchall())
    model = meta.get("embedding_model")
    dimension = meta.get("dimension")
    chunks = meta.get("chunks")
    source = meta.get("chunk_source")

    type_name = _one(
        conn,
        "select format_type(atttypid, atttypmod) from pg_attribute"
        " where attrelid = 'chunks'::regclass and attname = 'embedding'",
    )
    column_dimension = int(type_name[0].split("(")[1].rstrip(")")) if type_name else None

    ok_model = bool(model)
    ok_dimension = dimension == column_dimension
    actual_chunks = db.count_chunks(conn, "chunks")
    ok_chunks = chunks == actual_chunks
    ok_source = bool(source) and _exists(source)

    print(f"  embedding_model: {model!r} -> {'PASS' if ok_model else 'FAIL'}")
    print(
        f"  dimension: meta={dimension} column={column_dimension}"
        f" -> {'PASS' if ok_dimension else 'FAIL'}"
    )
    print(
        f"  chunks: meta={chunks} chunks_table={actual_chunks}"
        f" -> {'PASS' if ok_chunks else 'FAIL'}"
    )
    print(f"  chunk_source exists: {source!r} -> {'PASS' if ok_source else 'FAIL'}")

    ok = ok_model and ok_dimension and ok_chunks and ok_source
    print(f"  AC-B2: {'PASS' if ok else 'FAIL'}\n")
    return ok


def _exists(path: str) -> bool:
    from pathlib import Path

    return Path(path).is_file()


def check_b3(conn) -> bool:
    print("AC-B3 (FR-6): embeddings match the recorded model and limits")
    meta = dict(conn.execute("select key, value from corpus_meta").fetchall())
    ok_model = meta.get("embedding_model") == EXPECTED_MODEL
    page = _one(conn, "select count(*), count(distinct doc_id) from chunks")
    clause = _one(conn, "select count(*) from chunks_clause")
    page_null = _one(conn, "select count(*) from chunks where embedding is null")[0]
    page_long = _one(conn, "select count(*) from chunks where token_count > 512")[0]
    clause_null = _one(conn, "select count(*) from chunks_clause where embedding is null")[0]
    clause_long = _one(conn, "select count(*) from chunks_clause where token_count > 512")[0]

    ok_model = ok_model and meta.get("chunks") == page[0]
    ok_docs = page[1] == 50
    ok_page = page_null == 0 and page_long == 0
    ok_clause = clause_null == 0 and clause_long == 0 and clause[0] > 0

    print(f"  model and chunks meta: {meta.get('embedding_model')!r}, {meta.get('chunks')} -> {'PASS' if ok_model else 'FAIL'}")
    print(f"  distinct doc_id: {page[1]} -> {'PASS' if ok_docs else 'FAIL'}")
    print(f"  page chunks: null={page_null} over_512={page_long} -> {'PASS' if ok_page else 'FAIL'}")
    print(f"  clause chunks: count={clause[0]} null={clause_null} over_512={clause_long} -> {'PASS' if ok_clause else 'FAIL'}")

    ok = ok_model and ok_docs and ok_page and ok_clause
    print(f"  AC-B3: {'PASS' if ok else 'FAIL'}\n")
    return ok


def main() -> int:
    conn = db.connect()
    try:
        results = [check_b1(conn), check_b2(conn), check_b3(conn)]
    finally:
        conn.close()
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
