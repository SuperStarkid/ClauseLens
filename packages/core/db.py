"""Postgres + pgvector access: connection, schema, bulk load, ANN query.

One module so the eval runner and the API execute the same SQL -- if retrieval
changes, both see it (D4).

Vectors are passed as pgvector text literals (`'[0.1,0.2,...]'::vector`) rather than
registering the `vector` type on the connection. That keeps this module importable
and its CLI usable before the extension exists, at the cost of ~5 KB of text per
query, which is nothing next to the model call.

Connections are autocommit: Neon is remote, so a transaction spanning the whole bulk load
would hold locks for the duration of a network transfer. The exception is a dense ANN scan,
which runs in an explicit transaction so `hnsw.ef_search` can be bound to it
transaction-locally (D30).
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
from dotenv import load_dotenv

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
DIM = 384  # bge-small-en-v1.5 hidden size; also the vector(384) column
REPO = Path(__file__).resolve().parents[2]

# Retrievable chunk tables. The page-window corpus is the product index; `chunks_clause` is the
# finer-grained index measured in D27; `chunks_clause_ov120` is that window with a wider overlap
# (D36). An allowlist, not an f-string of user input: table names cannot be bound as parameters, so
# they are validated against exactly these.
TABLES = ("chunks", "chunks_clause", "chunks_clause_ov120")


def _table(name: str) -> str:
    """Validate a chunk table name so it can be interpolated safely."""
    if name not in TABLES:
        raise ValueError(f"unknown chunk table {name!r}; expected one of {TABLES}")
    return name


def dsn() -> str:
    """Connection string, or a clear failure explaining how to set it."""
    load_dotenv()
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        raise SystemExit(
            "DATABASE_URL is not set. Put the Neon connection string (keep ?sslmode=require)\n"
            "in .env, then re-run. See .env.example."
        )
    return url


def connect() -> psycopg.Connection:
    """Autocommit connection with a short connect timeout."""
    return psycopg.connect(dsn(), autocommit=True, connect_timeout=15)


def init_schema(conn: psycopg.Connection) -> None:
    """Create extension, tables and indexes (idempotent)."""
    try:
        conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
    except psycopg.errors.InsufficientPrivilege as exc:  # pragma: no cover - env specific
        raise SystemExit(
            f"could not create the vector extension: {exc}\n"
            "Enable pgvector on this database (on Neon: SQL editor -> "
            "`CREATE EXTENSION vector;`) and re-run."
        ) from exc


@contextmanager
def ensure_ef_search(conn: psycopg.Connection, depth: int):
    """Bind pgvector's HNSW candidate list to the transaction that runs one dense scan.

    pgvector defaults `hnsw.ef_search` to 40 and an HNSW scan returns **at most** that many rows,
    so `LIMIT 60` silently yielded 40 (D27). Raising it is only sound transaction-locally: a
    session-level setting can be left on a pooled backend and applied to another request's scan
    (the D29 defect), so `set_config(..., true)` (SQL `SET LOCAL`) and the scan must share one
    transaction.

    Use as a context manager and put the scan inside the block -- a bare call does nothing. On an
    otherwise-autocommit connection this issues `BEGIN`/`COMMIT` around the block; if the caller
    already has a transaction open it nests a savepoint instead, and the setting then lasts until
    that outer transaction ends. Below 40 the block is a no-op and opens no transaction. One
    connection must not be shared by concurrent threads, which `db.connect()`-per-request avoids.
    """
    if depth <= 40:
        yield
        return
    with conn.transaction():
        conn.execute("SELECT set_config('hnsw.ef_search', %s, true)", (str(int(depth)),))
        yield


def vector_literal(values: Sequence[float]) -> str:
    """Render a vector as pgvector's text form. Fixed precision keeps writes deterministic."""
    return "[" + ",".join(f"{float(v):.7f}" for v in values) + "]"


def count_chunks(conn: psycopg.Connection, table: str = "chunks") -> int:
    return conn.execute(f"SELECT count(*) FROM {_table(table)}").fetchone()[0]


def replace_chunks(
    conn: psycopg.Connection, rows: Iterable[dict[str, Any]], table: str = "chunks"
) -> int:
    """Truncate `chunks` and insert `rows`. Returns rows written.

    Truncate-then-insert rather than upsert: the embedder owns the whole table, and a
    partial update would leave vectors from two different models in one index, which
    would quietly corrupt every retrieval score.
    """
    payload = [
        (
            row["chunk_id"],
            row["doc_id"],
            row["page"],
            row["chunk_index"],
            row["text"],
            row["word_pieces"],
            row["token_count"],
            vector_literal(row["embedding"]),
        )
        for row in rows
    ]
    if not payload:
        raise SystemExit("refusing to truncate chunks: no rows to load")
    target = _table(table)
    conn.execute(f"TRUNCATE {target}")
    with conn.cursor() as cur:
        cur.executemany(
            f"INSERT INTO {target} (chunk_id, doc_id, page, chunk_index, text, word_pieces,"
            " token_count, embedding) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::vector)",
            payload,
        )
    return len(payload)


def _set_meta(conn: psycopg.Connection, values: dict[str, Any]) -> None:
    """Write provenance key/values into corpus_meta.

    Private: callers must use `set_corpus_meta`, which namespaces the keys so one
    corpus cannot overwrite another's record.
    """
    with conn.cursor() as cur:
        for key, value in values.items():
            cur.execute(
                "INSERT INTO corpus_meta (key, value) VALUES (%s, %s::jsonb)"
                " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                (key, json.dumps(value)),
            )


def set_corpus_meta(
    conn: psycopg.Connection, table: str, values: dict[str, Any]
) -> None:
    """Write provenance for one chunk table, namespaced by that table.

    Each value is stored as `<table>.<key>`, so loading the clause corpus cannot
    overwrite the page corpus's record. The page corpus (`chunks`) also writes
    the unprefixed keys, which `README.md` and older run files refer to.
    """
    target = _table(table)
    keys = {f"{target}.{key}": value for key, value in values.items()}
    if target == "chunks":
        keys.update(values)
    _set_meta(conn, keys)


def _relative(path: Path) -> str:
    """Repo-relative POSIX path for run provenance, falling back to the absolute path."""
    normalised = str(path).replace("\\", "/")
    root = str(REPO).replace("\\", "/")
    return normalised[len(root) + 1 :] if normalised.startswith(root + "/") else normalised


def _check_meta_matches(meta: dict[str, Any], rows: list[dict[str, Any]], chunks_path: Path) -> None:
    """Refuse a load when meta.json does not describe the chunks being written.

    `--load-only` and `--sync-meta` trust meta.json. If it was written for a
    different chunk file, the table would be filled from one corpus and stamped
    with another corpus's provenance. Runs before `db.connect()`, so a mismatch
    writes nothing. Pure function: no database, no network.
    """
    problems = []
    expected_source = _relative(chunks_path)
    if meta.get("chunk_source") != expected_source:
        problems.append(
            f"chunk_source {meta.get('chunk_source')!r} != {expected_source!r} for {chunks_path}"
        )
    if meta.get("chunks") != len(rows):
        problems.append(f"chunks {meta.get('chunks')!r} != {len(rows)} chunk rows to write")
    if problems:
        raise SystemExit(
            "refusing to load: meta.json does not describe these chunks ("
            + "; ".join(problems)
            + "); re-run without --load-only, or pass the --out-dir written for this --chunks file"
        )


DocFilter = str | Sequence[str] | None


def _doc_clause(doc_id: DocFilter, *, joiner: str = "") -> tuple[str, list[Any]]:
    """SQL condition restricting rows to one document or a candidate set of documents.

    A list is bound as one array (`doc_id = ANY(%s)`) rather than interpolated, so the
    two-stage retriever can pass a candidate set without building SQL by hand.
    """
    if doc_id is None:
        return ("", [])
    if isinstance(doc_id, str):
        return (f"doc_id = %s{joiner}", [doc_id])
    return (f"doc_id = ANY(%s){joiner}", [list(doc_id)])


def search(
    conn: psycopg.Connection,
    query_vector: Sequence[float],
    k: int = 8,
    doc_id: DocFilter = None,
    table: str = "chunks",
) -> list[dict[str, Any]]:
    """Top-k chunks by cosine distance, nearest first. `score` is cosine similarity.

    When `doc_id` is given, retrieval is restricted to that document (scoped mode) or to a
    candidate set of documents (stage two of the two-stage retriever): this isolates
    chunk-level retrieval from contract identification.
    """
    literal = vector_literal(query_vector)
    condition, doc_params = _doc_clause(doc_id)
    where = f"WHERE {condition}" if condition else ""
    params: list[Any] = [literal, *doc_params, literal, k]
    sql = (
        "SELECT chunk_id, doc_id, page, chunk_index, text, token_count,"
        " 1 - (embedding <=> %s::vector) AS score"
        f" FROM {_table(table)} {where} ORDER BY embedding <=> %s::vector LIMIT %s"
    )
    with ensure_ef_search(conn, k):
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            columns = [c.name for c in cur.description]
            return [dict(zip(columns, row)) for row in cur.fetchall()]


def lexical_search(
    conn: psycopg.Connection,
    query: str,
    k: int = 8,
    doc_id: DocFilter = None,
    table: str = "chunks",
) -> list[dict[str, Any]]:
    """Top-k chunks by Postgres full-text rank (tsvector/tsquery), nearest first.

    `score` is ts_rank (higher is more relevant). Returns the same row shape as
    `search()` so callers can fuse the two rankings without special-casing.
    When `doc_id` is given, retrieval is restricted to that document or candidate set.
    """
    where, doc_params = _doc_clause(doc_id, joiner=" AND ")
    params: list[Any] = [query, *doc_params, query, k]
    sql = (
        "SELECT chunk_id, doc_id, page, chunk_index, text, token_count,"
        " ts_rank(to_tsvector('english', text), plainto_tsquery('english', %s)) AS score"
        f" FROM {_table(table)}"
        f" WHERE {where}to_tsvector('english', text) @@ plainto_tsquery('english', %s)"
        " ORDER BY score DESC LIMIT %s"
    )
    with conn.cursor() as cur:
        cur.execute(sql, tuple(params))
        columns = [c.name for c in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]


def document_dense_scores(
    conn: psycopg.Connection,
    query_vector: Sequence[float],
    top_chunks: int = 5,
    limit: int = 50,
    table: str = "chunks",
) -> list[tuple[str, float]]:
    """Contract-level dense score: mean cosine of the document's `top_chunks` best chunks.

    Stage one of the two-stage retriever (D21). A single best chunk is a noisy document
    signal -- one boilerplate paragraph can rank high in forty contracts -- so the mean of
    the best few measures what the document is *about*, not one lucky passage.
    """
    sql = (
        f"WITH s AS (SELECT doc_id, 1 - (embedding <=> %s::vector) AS sim FROM {_table(table)}),"
        " r AS (SELECT doc_id, sim, row_number() OVER"
        " (PARTITION BY doc_id ORDER BY sim DESC) AS rn FROM s)"
        " SELECT doc_id, avg(sim) AS score FROM r WHERE rn <= %s"
        " GROUP BY doc_id ORDER BY score DESC LIMIT %s"
    )
    with ensure_ef_search(conn, top_chunks * limit):
        with conn.cursor() as cur:
            cur.execute(sql, (vector_literal(query_vector), top_chunks, limit))
            return [(row[0], float(row[1])) for row in cur.fetchall()]


def document_lexical_scores(
    conn: psycopg.Connection, query: str, limit: int = 50, table: str = "chunks"
) -> list[tuple[str, float]]:
    """Contract-level lexical score: ts_rank over the whole document text.

    Ranking each document's concatenated text (rather than its best chunk) length-normalises
    the score, so a long contract cannot win just by containing more text that matches.
    """
    sql = (
        "SELECT doc_id, ts_rank(to_tsvector('english', string_agg(text, ' ')),"
        f" plainto_tsquery('english', %s)) AS score FROM {_table(table)}"
        " WHERE to_tsvector('english', text) @@ plainto_tsquery('english', %s)"
        " GROUP BY doc_id ORDER BY score DESC LIMIT %s"
    )
    with conn.cursor() as cur:
        cur.execute(sql, (query, query, limit))
        return [(row[0], float(row[1])) for row in cur.fetchall()]


def candidate_dense_ranked(
    conn: psycopg.Connection,
    query_vector: Sequence[float],
    doc_ids: Sequence[str],
    per_doc: int,
    table: str = "chunks",
) -> list[dict[str, Any]]:
    """Each candidate document's `per_doc` best chunks by cosine, ranked *within* the document.

    Same rows, same order and the same `score` as calling `search()` once per document, in one
    window query (D23). The per-document rank is `rn`, so a caller can fuse two signals per
    document exactly as `retrieve(doc_id=...)` would.
    """
    sql = (
        "WITH s AS (SELECT chunk_id, doc_id, page, chunk_index,"
        f" embedding <=> %s::vector AS dist FROM {_table(table)} WHERE doc_id = ANY(%s)),"
        " r AS (SELECT chunk_id, doc_id, page, chunk_index, 1 - dist AS score,"
        " row_number() OVER (PARTITION BY doc_id ORDER BY dist) AS rn FROM s)"
        " SELECT chunk_id, doc_id, page, chunk_index, score, rn FROM r WHERE rn <= %s"
        " ORDER BY doc_id, rn"
    )
    depth = per_doc * len(doc_ids)
    if depth > 1000:
        # pgvector caps `hnsw.ef_search` at 1000. Asking for more rows per contract than that can
        # never be satisfied in one scan, so name the setting instead of letting pgvector raise.
        raise ValueError(
            f"per_doc ({per_doc}) x {len(doc_ids)} candidates is {depth} rows, over pgvector's "
            "hnsw.ef_search ceiling of 1000; lower the per-contract depth or the candidate count"
        )
    with ensure_ef_search(conn, depth):
        with conn.cursor() as cur:
            cur.execute(sql, (vector_literal(query_vector), list(doc_ids), per_doc))
            columns = [c.name for c in cur.description]
            return [dict(zip(columns, row)) for row in cur.fetchall()]


def candidate_lexical_ranked(
    conn: psycopg.Connection,
    query: str,
    doc_ids: Sequence[str],
    per_doc: int,
    table: str = "chunks",
) -> list[dict[str, Any]]:
    """Each candidate document's `per_doc` best chunks by full-text rank, in one window query.

    The lexical twin of `candidate_dense_ranked()` (D23): identical rows and order to one
    `lexical_search()` per document, with `rn` as the within-document rank.
    """
    sql = (
        "WITH s AS (SELECT chunk_id, doc_id, page, chunk_index,"
        " ts_rank(to_tsvector('english', text), plainto_tsquery('english', %s)) AS score"
        f" FROM {_table(table)} WHERE doc_id = ANY(%s)"
        " AND to_tsvector('english', text) @@ plainto_tsquery('english', %s)),"
        " r AS (SELECT chunk_id, doc_id, page, chunk_index, score,"
        " row_number() OVER (PARTITION BY doc_id ORDER BY score DESC) AS rn FROM s)"
        " SELECT chunk_id, doc_id, page, chunk_index, score, rn FROM r WHERE rn <= %s"
        " ORDER BY doc_id, rn"
    )
    with conn.cursor() as cur:
        cur.execute(sql, (query, list(doc_ids), query, per_doc))
        columns = [c.name for c in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]


def page_chunks(conn: psycopg.Connection, doc_id: str, page: int) -> list[dict[str, Any]]:
    """Every chunk cut from one page, in chunk order -- the oracle eval's context (D16).

    These chunks carry no `score`: they were not ranked, they were *given* to the model, so a
    cosine score here would be a fiction. Callers that print one must handle its absence.
    """
    sql = (
        "SELECT chunk_id, doc_id, page, chunk_index, text, token_count"
        " FROM chunks WHERE doc_id = %s AND page = %s ORDER BY chunk_index"
    )
    with conn.cursor() as cur:
        cur.execute(sql, (doc_id, page))
        columns = [c.name for c in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]


def chunk_texts(
    conn: psycopg.Connection, chunk_ids: Sequence[str], table: str = "chunks"
) -> dict[str, str]:
    """Return `chunk_id -> text` for the given ids from one validated chunk table.

    Used by the offline citation-faithfulness re-grade (D32): a run file keeps a citation as
    a rank plus a chunk id, not the passage text, so the verifier reads exactly the text the
    model was shown from the same table the run used.
    """
    ids = list(dict.fromkeys(chunk_ids))
    if not ids:
        return {}
    sql = f"SELECT chunk_id, text FROM {_table(table)} WHERE chunk_id = ANY(%s)"
    with conn.cursor() as cur:
        cur.execute(sql, (ids,))
        return {chunk_id: text for chunk_id, text in cur.fetchall()}


def chunk_neighbourhood(
    conn: psycopg.Connection,
    hits: Sequence[dict[str, Any]],
    radius: int = 1,
    table: str = "chunks",
) -> list[dict[str, Any]]:
    """Every chunk within `radius` positions of each `hit` in the same contract, in reading order
    (D43).

    `chunk_index` restarts on every page of this corpus (D20), so an index range is not a
    neighbourhood: joining on it would pull the same index from every page of the contract. The
    positions are therefore recomputed per contract as `row_number() OVER (ORDER BY page,
    chunk_index)`, which also lets a neighbourhood cross a page break -- the D34 page-boundary miss
    needs its successor on the next page. Nothing is ranked here; these rows are the read-time
    neighbourhood of a selected chunk, not new candidates, so the caller keeps the selected
    chunk's own `score`, `page` and `chunk_id`.
    """
    if not hits or radius < 0:
        return []
    sql = (
        "WITH k(parent_id, doc_id) AS ("
        " SELECT * FROM unnest(%s::text[], %s::text[])),"
        " pos AS ("
        " SELECT chunk_id, doc_id, page, chunk_index, text, token_count,"
        f" row_number() OVER (PARTITION BY doc_id ORDER BY page, chunk_index) AS pos"
        f" FROM {_table(table)} WHERE doc_id = ANY(%s)),"
        " centre AS ("
        " SELECT k.parent_id, k.doc_id, p.pos FROM k JOIN pos p ON p.chunk_id = k.parent_id)"
        " SELECT c.parent_id, p.chunk_id, p.doc_id, p.page, p.chunk_index, p.text, p.token_count"
        " FROM centre c JOIN pos p"
        " ON p.doc_id = c.doc_id AND p.pos BETWEEN c.pos - %s AND c.pos + %s"
        " ORDER BY c.parent_id, p.pos"
    )
    with conn.cursor() as cur:
        cur.execute(
            sql,
            (
                [hit["chunk_id"] for hit in hits],
                [hit["doc_id"] for hit in hits],
                sorted({hit["doc_id"] for hit in hits}),
                radius,
                radius,
            ),
        )
        columns = [c.name for c in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]


def _main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="ClauseLens database utilities")
    parser.add_argument("--init", action="store_true", help="apply schema.sql (idempotent)")
    args = parser.parse_args(argv)

    conn = connect()
    if args.init:
        init_schema(conn)
        print(f"schema applied ({SCHEMA_PATH.name})")
    print("chunks in database:", count_chunks(conn))
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
