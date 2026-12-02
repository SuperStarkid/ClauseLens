"""Known-answer tests for the pure RRF helpers (no database)."""

from __future__ import annotations

import unittest

from packages.core.retrieve import _rrf_fuse, _rrf_order


class RrfOrderTests(unittest.TestCase):
    def test_fuses_two_rankings(self):
        self.assertEqual(_rrf_order([["a", "b"], ["b", "c"]], 3), ["b", "a", "c"])

    def test_limit_truncates(self):
        self.assertEqual(_rrf_order([["a", "b"]], 1), ["a"])

    def test_empty_inputs_return_empty(self):
        self.assertEqual(_rrf_order([[], []], 5), [])


class RrfFuseTests(unittest.TestCase):
    def test_orders_and_preserves_rows(self):
        dense = [{"chunk_id": "a", "text": "A"}, {"chunk_id": "b", "text": "B"}]
        lexical = [{"chunk_id": "b", "text": "B"}, {"chunk_id": "c", "text": "C"}]
        fused = _rrf_fuse(dense, lexical, 3)
        self.assertEqual([row["chunk_id"] for row in fused], ["b", "a", "c"])
        self.assertEqual({row["chunk_id"] for row in fused}, {"a", "b", "c"})

    def test_scores_are_rrf_values(self):
        dense = [{"chunk_id": "a", "text": "A"}, {"chunk_id": "b", "text": "B"}]
        lexical = [{"chunk_id": "b", "text": "B"}, {"chunk_id": "c", "text": "C"}]
        fused = {row["chunk_id"]: row["score"] for row in _rrf_fuse(dense, lexical, 3)}
        self.assertEqual(fused["b"], 0.032522)
        self.assertEqual(fused["a"], 0.016393)
        self.assertEqual(fused["c"], 0.016129)

    def test_empty_returns_empty(self):
        self.assertEqual(_rrf_fuse([], [], 5), [])


if __name__ == "__main__":
    unittest.main()
