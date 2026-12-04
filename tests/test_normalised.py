"""Known-answer tests for the per-contract normalised stage two (no database)."""

from __future__ import annotations

import unittest
from unittest import mock

from packages.core import db, retrieve


def _row(chunk_id: str, doc_id: str, score: float) -> dict[str, object]:
    return {
        "chunk_id": chunk_id,
        "doc_id": doc_id,
        "page": 1,
        "chunk_index": 0,
        "score": score,
        "rn": 1,
    }


class PerContractNormalisationTests(unittest.TestCase):
    def order(self, dense, lexical=()):
        return [row["chunk_id"] for row in retrieve._normalise_per_contract(dense, lexical)]

    def scores(self, dense, lexical=()):
        return {row["chunk_id"]: row["score"] for row in retrieve._normalise_per_contract(dense, lexical)}

    def test_each_contracts_best_chunk_scores_one_on_its_signal(self):
        dense = [_row("a1", "a", 0.50), _row("a2", "a", 0.40), _row("b1", "b", 0.30)]
        # Dense-only: the mean is 0.5 x dense, so a contract's best chunk is 0.5 and its worst 0.
        self.assertEqual(self.scores(dense), {"a1": 0.5, "a2": 0.0, "b1": 0.5})

    def test_normalisation_is_within_contract_not_global(self):
        # Globally a2 (0.45) beats b1 (0.30); within their own contracts a1 and b1 are both best,
        # so the two leaders come first and the raw score only decides the tie between them.
        dense = [
            _row("a1", "a", 0.50),
            _row("a2", "a", 0.45),
            _row("b1", "b", 0.30),
            _row("b2", "b", 0.29),
        ]
        self.assertEqual(self.order(dense), ["a1", "b1", "a2", "b2"])

    def test_a_contract_with_no_spread_is_not_dropped(self):
        dense = [_row("a1", "a", 0.20)]
        self.assertEqual(self.scores(dense), {"a1": 0.5})

    def test_a_signal_missing_for_a_chunk_counts_as_zero(self):
        dense = [_row("a1", "a", 0.50), _row("a2", "a", 0.40)]
        lexical = [_row("b1", "b", 3.0)]
        scores = self.scores(dense, lexical)
        self.assertEqual(scores["b1"], 0.5)  # lexical best of its contract, no dense match
        self.assertEqual(scores["a1"], 0.5)

    def test_the_two_signals_average(self):
        # a1 is best dense and worst lexical, a2 the reverse: both land on 0.5, tie broken on raw
        # dense, so a1 leads.
        dense = [_row("a1", "a", 0.50), _row("a2", "a", 0.40)]
        lexical = [_row("a2", "a", 0.9), _row("a1", "a", 0.1)]
        self.assertEqual(self.scores(dense, lexical), {"a1": 0.5, "a2": 0.5})
        self.assertEqual(self.order(dense, lexical), ["a1", "a2"])

    def test_equal_raw_scores_fall_back_to_chunk_id(self):
        dense = [_row("z9", "a", 0.5), _row("a9", "b", 0.5)]
        self.assertEqual(self.order(dense), ["a9", "z9"])


class RetrieveNormalisedTests(unittest.TestCase):
    def test_returns_the_normalised_order_and_attaches_text(self):
        dense = [_row("a1", "a", 0.50), _row("b1", "b", 0.30)]
        with mock.patch.object(retrieve, "embed_query", return_value=[0.0]), mock.patch.object(
            db, "candidate_dense_ranked", return_value=dense
        ), mock.patch.object(
            db, "candidate_lexical_ranked", return_value=[]
        ), mock.patch.object(
            db,
            "chunk_texts_with_counts",
            return_value={"a1": {"text": "clause text", "token_count": 7}},
        ):
            hits = retrieve.retrieve_normalised("q", ["a", "b"], k=1, conn=object(), table="chunks")
        self.assertEqual([hit["chunk_id"] for hit in hits], ["a1"])
        self.assertEqual(hits[0]["text"], "clause text")
        self.assertEqual(hits[0]["token_count"], 7)

    def test_k_truncates_the_pooled_order(self):
        dense = [_row(f"a{i}", "a", 0.50 - i * 0.01) for i in range(3)]
        with mock.patch.object(retrieve, "embed_query", return_value=[0.0]), mock.patch.object(
            db, "candidate_dense_ranked", return_value=dense
        ), mock.patch.object(
            db, "candidate_lexical_ranked", return_value=[]
        ), mock.patch.object(db, "chunk_texts_with_counts", return_value={}):
            hits = retrieve.retrieve_normalised("q", ["a"], k=2, conn=object(), table="chunks")
        self.assertEqual([hit["chunk_id"] for hit in hits], ["a0", "a1"])
        self.assertEqual(hits[0]["token_count"], 0)


if __name__ == "__main__":
    unittest.main()
