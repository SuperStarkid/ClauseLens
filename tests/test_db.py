"""Known-answer tests for the pure database helpers (no connection)."""

from __future__ import annotations

import json
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from packages.core import db
from packages.core.db import _table, set_corpus_meta, vector_literal

REPO = Path(db.__file__).resolve().parents[2]
PAGE_CHUNKS_PATH = REPO / "data" / "chunks" / "chunks.jsonl"


class VectorLiteralTests(unittest.TestCase):
    def test_fixed_seven_decimal_places(self):
        self.assertEqual(
            vector_literal([0.1, -2, 3.14159265]), "[0.1000000,-2.0000000,3.1415927]"
        )

    def test_empty_vector(self):
        self.assertEqual(vector_literal([]), "[]")


class _FakeCursor:
    """Records `corpus_meta` upserts and applies them to a dict."""

    def __init__(self, rows: dict[str, object]) -> None:
        self._rows = rows

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def execute(self, statement: str, params: tuple[str, str]) -> None:
        if "corpus_meta" not in statement:
            raise AssertionError(f"upsert targets an unexpected table: {statement!r}")
        key, value = params
        self._rows[key] = json.loads(value)


class _FakeConnection:
    def __init__(self) -> None:
        self.rows: dict[str, object] = {}

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.rows)


PAGE = {"chunks": 1659, "chunk_source": "data/chunks/chunks.jsonl"}
CLAUSE = {"chunks": 4657, "chunk_source": "data/chunks/clause-chunks.jsonl"}


class ReplaceChunksTests(unittest.TestCase):
    def test_replacement_and_provenance_share_one_transaction(self):
        row = {
            "chunk_id": "doc:p1:c0",
            "doc_id": "doc",
            "page": 1,
            "chunk_index": 0,
            "text": "governing law",
            "word_pieces": 2,
            "token_count": 2,
            "embedding": [0.1],
        }
        for failure_at in (None, "insert", "metadata"):
            with self.subTest(failure_at=failure_at):
                events = []
                conn = mock.MagicMock()
                cursor = conn.cursor.return_value.__enter__.return_value

                @contextmanager
                def transact():
                    events.append("begin")
                    try:
                        yield
                    except RuntimeError:
                        events.append("rollback")
                        raise
                    else:
                        events.append("commit")

                def record(operation):
                    events.append(operation)
                    if operation == failure_at:
                        raise RuntimeError("could not write")

                conn.transaction.side_effect = transact
                conn.execute.side_effect = lambda *_: record("truncate")
                cursor.executemany.side_effect = lambda *_: record("insert")
                cursor.execute.side_effect = lambda *_: record("metadata")

                if failure_at is None:
                    self.assertEqual(
                        db.replace_chunks(conn, [row], "chunks_clause", meta={"chunks": 1}), 1
                    )
                    self.assertEqual(events, ["begin", "truncate", "insert", "metadata", "commit"])
                else:
                    with self.assertRaises(RuntimeError):
                        db.replace_chunks(conn, [row], "chunks_clause", meta={"chunks": 1})
                    expected = ["begin", "truncate", "insert"]
                    if failure_at == "metadata":
                        expected.append("metadata")
                    self.assertEqual(events, [*expected, "rollback"])


class CorpusMetaTests(unittest.TestCase):
    """`set_corpus_meta` keeps one record per corpus, in any load order."""

    def _write(self, order: list[tuple[str, dict[str, object]]]) -> dict[str, object]:
        conn = _FakeConnection()
        for table, values in order:
            set_corpus_meta(conn, table, values)  # type: ignore[arg-type]
        return conn.rows

    def _assert_kept(self, rows: dict[str, object]) -> None:
        self.assertEqual(rows["chunks.chunks"], 1659)
        self.assertEqual(rows["chunks.chunk_source"], "data/chunks/chunks.jsonl")
        self.assertEqual(rows["chunks_clause.chunks"], 4657)
        self.assertEqual(
            rows["chunks_clause.chunk_source"], "data/chunks/clause-chunks.jsonl"
        )
        self.assertEqual(rows["chunks"], 1659)
        self.assertEqual(rows["chunk_source"], "data/chunks/chunks.jsonl")
        self.assertEqual(
            set(rows),
            {
                "chunks",
                "chunk_source",
                "chunks.chunks",
                "chunks.chunk_source",
                "chunks_clause.chunks",
                "chunks_clause.chunk_source",
            },
        )

    def test_page_then_clause_keeps_both(self):
        self._assert_kept(self._write([("chunks", PAGE), ("chunks_clause", CLAUSE)]))

    def test_clause_then_page_keeps_both(self):
        self._assert_kept(self._write([("chunks_clause", CLAUSE), ("chunks", PAGE)]))

    def test_clause_writes_no_unprefixed_keys(self):
        rows = self._write([("chunks_clause", CLAUSE)])
        self.assertEqual(sorted(rows), ["chunks_clause.chunk_source", "chunks_clause.chunks"])

    def test_unlisted_table_raises_before_any_write(self):
        conn = _FakeConnection()
        with self.assertRaises(ValueError):
            set_corpus_meta(conn, "corpus_meta", PAGE)  # type: ignore[arg-type]
        self.assertEqual(conn.rows, {})


class TableAllowlistTests(unittest.TestCase):
    def test_known_tables(self):
        self.assertEqual(_table("chunks"), "chunks")
        self.assertEqual(_table("chunks_clause"), "chunks_clause")

    def test_unknown_table_raises(self):
        with self.assertRaises(ValueError):
            _table("chunks; DROP TABLE chunks")

    def test_other_known_but_unlisted_table_raises(self):
        with self.assertRaises(ValueError):
            _table("corpus_meta")


class MetaGuardTests(unittest.TestCase):
    """`embed._check_meta_matches` refuses a load whose meta does not describe the rows."""

    def _rows(self, n: int = 2) -> list[dict[str, object]]:
        return [{} for _ in range(n)]

    def test_matching_meta_is_accepted(self):
        meta = {"chunk_source": "data/chunks/chunks.jsonl", "chunks": 2}
        db._check_meta_matches(meta, self._rows(2), PAGE_CHUNKS_PATH)  # no raise

    def test_mismatched_count_is_refused(self):
        meta = {"chunk_source": "data/chunks/chunks.jsonl", "chunks": 3}
        with self.assertRaises(SystemExit):
            db._check_meta_matches(meta, self._rows(2), PAGE_CHUNKS_PATH)

    def test_mismatched_source_is_refused(self):
        meta = {"chunk_source": "data/chunks/clause-chunks.jsonl", "chunks": 2}
        with self.assertRaises(SystemExit):
            db._check_meta_matches(meta, self._rows(2), PAGE_CHUNKS_PATH)

    def test_empty_meta_is_refused(self):
        with self.assertRaises(SystemExit):
            db._check_meta_matches({}, self._rows(2), PAGE_CHUNKS_PATH)


class _FakeTransaction:
    """Records whether a transaction was opened by `ensure_ef_search`."""

    def __init__(self, conn: "_FakeEfConn") -> None:
        self.conn = conn

    def __enter__(self) -> "_FakeTransaction":
        self.conn.transactions += 1
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False


class _FakeEfConn:
    """Minimal connection stand-in for `ensure_ef_search` (no real DB)."""

    def __init__(self) -> None:
        self.transactions = 0
        self.executes: list[tuple[str, tuple[object, ...] | None]] = []

    def transaction(self) -> _FakeTransaction:
        return _FakeTransaction(self)

    def execute(self, statement: str, params: tuple[object, ...] | None = None) -> None:
        self.executes.append((statement, params))


class EnsureEfSearchTests(unittest.TestCase):
    """`ensure_ef_search` sets the GUC only above 40, inside a transaction."""

    def test_depth_at_or_below_40_is_a_no_op(self):
        for depth in (1, 39, 40):
            conn = _FakeEfConn()
            with db.ensure_ef_search(conn, depth):  # type: ignore[arg-type]
                pass
            self.assertEqual(conn.transactions, 0, f"depth={depth}")
            self.assertEqual(conn.executes, [], f"depth={depth}")

    def test_depth_above_40_opens_a_transaction_and_sets_the_guc(self):
        conn = _FakeEfConn()
        with db.ensure_ef_search(conn, 60):  # type: ignore[arg-type]
            pass
        self.assertEqual(conn.transactions, 1)
        self.assertEqual(len(conn.executes), 1)
        stmt, params = conn.executes[0]
        self.assertIn("set_config", stmt)
        self.assertIn("hnsw.ef_search", stmt)
        self.assertTrue(stmt.endswith("true)"))
        self.assertEqual(params, ("60",))

    def test_depth_is_coerced_to_int_in_params(self):
        conn = _FakeEfConn()
        with db.ensure_ef_search(conn, 50.9):  # type: ignore[arg-type]
            pass
        self.assertEqual(conn.executes[0][1], ("50",))


if __name__ == "__main__":
    unittest.main()
