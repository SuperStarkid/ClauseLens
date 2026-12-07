"""AC-B4 (FR-16): degraded `/ask` returns citations and an error, never 500.

The database connection, the retrieval call, and the model are replaced, so this
check needs no database, no key, and no network. `TestClient` runs the ASGI app
in process. Network access is blocked for the duration of each test, and
`test_network_is_blocked` asserts that the block is active.
"""

from __future__ import annotations

import socket
import unittest
from contextlib import contextmanager
from unittest import mock

import psycopg
from fastapi.testclient import TestClient

import services.api.app as api
from packages.core.models.base import ModelError
from packages.core.models.stub import StubModel

HITS = [
    {
        "chunk_id": "d1:p1:c0",
        "doc_id": "d1",
        "page": 1,
        "chunk_index": 0,
        "text": "alpha beta",
        "token_count": 2,
        "score": 0.03,
    },
    {
        "chunk_id": "d2:p2:c3",
        "doc_id": "d2",
        "page": 2,
        "chunk_index": 3,
        "text": "gamma",
        "token_count": 1,
        "score": 0.02,
    },
]

QUESTION = {"question": "what law governs this agreement?", "k": 2}

class NetworkBlocked(RuntimeError):
    """Raised when a test tries to open a network connection."""


# Patch the connect methods rather than the socket class. asyncio's Windows event
# loop builds a self-pipe with `socket.socketpair()`, which falls back to a
# loopback TCP connection. Replacing the class breaks the loop, and blocking
# loopback breaks the self-pipe. External addresses are blocked; loopback is
# allowed only because the event loop needs it.
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_REAL_CONNECT = socket.socket.connect
_REAL_CONNECT_EX = socket.socket.connect_ex
_REAL_CREATE_CONNECTION = socket.create_connection


def _host(address) -> str:
    return str(address[0]) if isinstance(address, tuple) and address else ""


def _blocked_connect(self, address, *args, **kwargs):
    if _host(address) in _LOOPBACK:
        return _REAL_CONNECT(self, address, *args, **kwargs)
    raise NetworkBlocked(f"external connection blocked for AC-B4: {address!r}")


def _blocked_connect_ex(self, address, *args, **kwargs):
    if _host(address) in _LOOPBACK:
        return _REAL_CONNECT_EX(self, address, *args, **kwargs)
    raise NetworkBlocked(f"external connection blocked for AC-B4: {address!r}")


def _blocked_connection(address, *args, **kwargs):
    if _host(address) in _LOOPBACK:
        return _REAL_CREATE_CONNECTION(address, *args, **kwargs)
    raise NetworkBlocked(f"external connection blocked for AC-B4: {address!r}")


class _FailingModel:
    name = "failing-v1"

    def generate(self, system: str, prompt: str):
        raise ModelError("provider failed")


class DegradedAskTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(
            mock.patch.object(socket.socket, "connect", _blocked_connect, create=True)
        )
        self.enterContext(
            mock.patch.object(socket.socket, "connect_ex", _blocked_connect_ex, create=True)
        )
        self.enterContext(
            mock.patch.object(socket, "create_connection", _blocked_connection)
        )
        self.conn = object()
        self.connection_in_use = False
        pool = mock.Mock()
        pool.connection.side_effect = self._connection
        self.enterContext(mock.patch.object(api, "_pool_enabled", return_value=True))
        self.enterContext(mock.patch.object(api, "_build_pool", return_value=pool))
        self.enterContext(mock.patch.object(api, "warm"))
        self.client = self.enterContext(TestClient(api.app))

    @contextmanager
    def _connection(self):
        self.connection_in_use = True
        try:
            yield self.conn
        finally:
            self.connection_in_use = False

    def _post(self, model) -> dict:
        with (
            mock.patch.object(api, "retrieve", return_value=HITS),
            mock.patch.object(api, "get_model", return_value=model),
        ):
            response = self.client.post("/ask", json=QUESTION)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_external_network_is_blocked(self) -> None:
        with socket.socket() as sock:
            with self.assertRaises(NetworkBlocked):
                sock.connect(("192.0.2.1", 80))
        with self.assertRaises(NetworkBlocked):
            socket.create_connection(("192.0.2.1", 80))

    def test_missing_model_returns_citations_and_error(self) -> None:
        body = self._post(None)
        self.assertIsNone(body["answer"])
        self.assertTrue(body["answer_error"])
        self.assertEqual(len(body["citations"]), 2)
        self.assertEqual(body["cited_ranks"], [])

    def test_provider_failure_returns_citations_and_error(self) -> None:
        body = self._post(_FailingModel())
        self.assertIsNone(body["answer"])
        self.assertIn("generation failed", body["answer_error"])
        self.assertEqual(len(body["citations"]), 2)

    def test_malformed_model_citations_return_retrieved_passages(self) -> None:
        body = self._post(StubModel('{"answer":"Answer.","citations":2}'))
        self.assertIsNone(body["answer"])
        self.assertIn("must be an array", body["answer_error"])
        self.assertEqual(len(body["citations"]), 2)

    def test_default_depth_and_connection_release_before_generation(self) -> None:
        def retrieve_hits(question, *, k, conn):
            self.assertTrue(self.connection_in_use)
            self.assertIs(conn, self.conn)
            self.assertEqual(k, api.DEFAULT_K)
            return HITS

        def generate(system, prompt):
            self.assertFalse(self.connection_in_use)
            return StubModel('{"answer":"Answer.","citations":[1]}').generate(system, prompt)

        model = mock.Mock()
        model.generate.side_effect = generate
        with (
            mock.patch.object(api, "retrieve", side_effect=retrieve_hits),
            mock.patch.object(api, "get_model", return_value=model),
        ):
            response = self.client.post("/ask", json={"question": QUESTION["question"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["cited_ranks"], [1])
        self.assertFalse(self.connection_in_use)

    def test_health_counts_the_active_index(self) -> None:
        with mock.patch.object(api.db, "count_chunks", return_value=42) as count:
            response = self.client.get("/health")
        count.assert_called_once_with(self.conn, table=api.DEFAULT_CHUNK_TABLE)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["chunks"], 42)

    def test_unpooled_query_failure_closes_connection_and_returns_503(self) -> None:
        conn = mock.Mock()
        with (
            mock.patch.object(api.app.state, "pool", None),
            mock.patch.object(api.db, "connect", return_value=conn),
            mock.patch.object(api, "retrieve", side_effect=psycopg.OperationalError("query failed")),
        ):
            response = self.client.post("/ask", json=QUESTION)
        conn.close.assert_called_once_with()
        self.assertEqual(response.status_code, 503)

    def test_health_reports_an_empty_active_index(self) -> None:
        with mock.patch.object(api.db, "count_chunks", return_value=0):
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 503)
        self.assertIn(api.DEFAULT_CHUNK_TABLE, response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
