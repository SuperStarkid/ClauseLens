"""Known-answer tests for the stage-two quota picker (no database)."""

from __future__ import annotations

import unittest
from unittest import mock

from packages.core import db, retrieve


def _row(chunk_id: str, doc_id: str) -> dict[str, object]:
    return {"chunk_id": chunk_id, "doc_id": doc_id, "page": 1, "chunk_index": 0, "score": 0.5}


class QuotaPickTests(unittest.TestCase):
    def pick(self, per_doc, per_contract=2, k=4):
        """Run retrieve_quota against a fixed per-contract ranking, with no database."""
        with mock.patch.object(retrieve, "drill_candidates", return_value=per_doc), mock.patch.object(
            db, "chunk_texts_with_counts", return_value={}
        ):
            return retrieve.retrieve_quota(
                "q", list(per_doc), per_contract, k=k, conn=object(), table="chunks"
            )

    def test_best_chunk_of_each_contract_comes_first(self):
        per_doc = {
            "a": [_row("a1", "a"), _row("a2", "a")],
            "b": [_row("b1", "b"), _row("b2", "b")],
        }
        self.assertEqual([h["chunk_id"] for h in self.pick(per_doc)], ["a1", "b1", "a2", "b2"])

    def test_quota_caps_what_a_contract_can_contribute(self):
        per_doc = {"a": [_row(f"a{i}", "a") for i in range(5)], "b": [_row("b1", "b")]}
        picked = self.pick(per_doc, per_contract=1, k=10)
        self.assertEqual([h["chunk_id"] for h in picked], ["a0", "b1"])

    def test_k_stops_the_interleave(self):
        per_doc = {"a": [_row("a1", "a"), _row("a2", "a")], "b": [_row("b1", "b")]}
        self.assertEqual([h["chunk_id"] for h in self.pick(per_doc, k=2)], ["a1", "b1"])

    def test_empty_candidate_does_not_break_the_round(self):
        per_doc = {"a": [_row("a1", "a"), _row("a2", "a")], "b": []}
        self.assertEqual([h["chunk_id"] for h in self.pick(per_doc, k=4)], ["a1", "a2"])

    def test_text_is_attached_from_the_chunk_lookup(self):
        per_doc = {"a": [_row("a1", "a")]}
        with mock.patch.object(retrieve, "drill_candidates", return_value=per_doc), mock.patch.object(
            db, "chunk_texts_with_counts", return_value={"a1": {"text": "clause text", "token_count": 7}}
        ):
            hits = retrieve.retrieve_quota("q", ["a"], 1, k=1, conn=object(), table="chunks")
        self.assertEqual(hits[0]["text"], "clause text")
        self.assertEqual(hits[0]["token_count"], 7)


class FloorThenPoolTests(unittest.TestCase):
    def run_arm(self, per_doc, pooled, k):
        with mock.patch.object(retrieve, "drill_candidates", return_value=per_doc), mock.patch.object(
            retrieve, "retrieve", return_value=pooled
        ) as pooled_call, mock.patch.object(db, "chunk_texts_with_counts", return_value={}):
            hits = retrieve.retrieve_floor_then_pool(
                "q", list(per_doc), k=k, conn=object(), table="chunks"
            )
        return hits, pooled_call

    def test_floor_comes_first_then_the_pooled_order(self):
        per_doc = {"a": [_row("a1", "a")], "b": [_row("b1", "b")]}
        pooled = [_row("a1", "a"), _row("a2", "a"), _row("b1", "b"), _row("b2", "b")]
        hits, _ = self.run_arm(per_doc, pooled, k=4)
        self.assertEqual([h["chunk_id"] for h in hits], ["a1", "b1", "a2", "b2"])

    def test_a_floor_chunk_is_not_repeated_by_the_fill(self):
        per_doc = {"a": [_row("a1", "a")], "b": [_row("b1", "b")]}
        pooled = [_row("a1", "a"), _row("b1", "b"), _row("a2", "a")]
        hits, _ = self.run_arm(per_doc, pooled, k=3)
        self.assertEqual([h["chunk_id"] for h in hits], ["a1", "b1", "a2"])

    def test_a_full_floor_skips_the_pooled_query(self):
        per_doc = {"a": [_row("a1", "a")], "b": [_row("b1", "b")]}
        hits, pooled_call = self.run_arm(per_doc, [_row("a2", "a")], k=2)
        self.assertEqual([h["chunk_id"] for h in hits], ["a1", "b1"])
        pooled_call.assert_not_called()

    def test_k_below_the_candidate_count_truncates_the_floor(self):
        per_doc = {
            "a": [_row("a1", "a")],
            "b": [_row("b1", "b")],
            "c": [_row("c1", "c")],
        }
        hits, _ = self.run_arm(per_doc, [], k=2)
        self.assertEqual([h["chunk_id"] for h in hits], ["a1", "b1"])


if __name__ == "__main__":
    unittest.main()
