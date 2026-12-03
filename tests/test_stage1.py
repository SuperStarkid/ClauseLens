"""Known-answer tests for the stage-one ranking diagnostic (no database)."""

from __future__ import annotations

import unittest

from services.eval.diagnose_stage1 import rank_of, summarise, weighted_rrf


def items(*rank_triples):
    return [
        {"item_id": f"g{index:03d}", "clause": "c", "ranks": {"dense": d, "lexical": l, "rrf": r}}
        for index, (d, l, r) in enumerate(rank_triples, start=1)
    ]


class WeightedRrfTests(unittest.TestCase):
    def test_each_ranking_contributes_reciprocal_rank(self):
        fused = weighted_rrf({"dense": ["a", "b"], "lexical": ["b", "a"]}, {"dense": 1, "lexical": 1}, 10)
        # every document appears at rank 1 and 2 once, so the scores tie and the input order decides
        self.assertEqual(sorted(fused), ["a", "b"])

    def test_a_zero_weight_signal_is_ignored(self):
        fused = weighted_rrf(
            {"dense": ["a", "b"], "lexical": ["b", "a"]}, {"dense": 1, "lexical": 0}, 10
        )
        self.assertEqual(fused, ["a", "b"])

    def test_weight_moves_the_order(self):
        fused = weighted_rrf(
            {"dense": ["a", "b"], "lexical": ["b", "a"]}, {"dense": 1, "lexical": 3}, 10
        )
        self.assertEqual(fused[0], "b")

    def test_limit_truncates_without_reordering(self):
        self.assertEqual(weighted_rrf({"dense": ["a", "b", "c"]}, {"dense": 1}, 2), ["a", "b"])


class RankOfTests(unittest.TestCase):
    def test_rank_is_one_based(self):
        self.assertEqual(rank_of(["a", "b", "c"], "b"), 2)

    def test_missing_is_none(self):
        self.assertIsNone(rank_of(["a"], "z"))


class SummariseTests(unittest.TestCase):
    def test_hits_count_ranks_within_each_cutoff(self):
        rows = items((1, 9, 2), (20, 30, 25), (None, 3, None))
        summary = summarise(rows, ["rrf"])
        self.assertEqual(summary["variants"]["rrf"]["hit@20"], 1)
        self.assertEqual(summary["variants"]["rrf"]["hit@30"], 2)  # ranks 2 and 25
        self.assertEqual(summary["best_signal"]["hit@20"], 3)  # dense 1, lexical 9, dense 20
        self.assertEqual(summary["best_signal"]["hit@40"], 3)  # lexical 30 also counts

    def test_median_rank_ignores_missing(self):
        rows = items((3, None, None), (1, None, None), (None, None, None))
        self.assertEqual(summarise(rows, ["rrf"])["median_rank"]["dense"], 3)


if __name__ == "__main__":
    unittest.main()
