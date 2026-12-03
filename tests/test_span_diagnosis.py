"""Known-answer tests for the D34 span metric and the miss taxonomy (no database)."""

from __future__ import annotations

import unittest

from services.eval.diagnose_spans import classify, merge_windows
from services.eval.metrics import coverage_of, span_coverage, span_rank, summarise_spans

CLAUSE = "the laws of the state of delaware govern this agreement"


def hits(*texts: str) -> list[dict[str, str]]:
    return [{"chunk_id": str(index), "text": text} for index, text in enumerate(texts, start=1)]


class SpanRankTests(unittest.TestCase):
    def test_rank_of_first_containing_chunk(self):
        self.assertEqual(
            span_rank(hits("unrelated text", f"whereas {CLAUSE} applies"), CLAUSE), 2
        )

    def test_miss_is_none(self):
        self.assertIsNone(span_rank(hits("laws of delaware", CLAUSE[:-10]), CLAUSE))

    def test_normalised_comparison_ignores_case_and_punctuation(self):
        self.assertEqual(
            span_rank(hits("The Laws of the State of Delaware, govern this agreement."), CLAUSE), 1
        )

    def test_empty_span_is_none(self):
        self.assertIsNone(span_rank(hits(CLAUSE), "   "))


class SpanCoverageTests(unittest.TestCase):
    def test_full_containment_is_one(self):
        self.assertEqual(span_coverage(hits(f"x {CLAUSE} y"), CLAUSE), 1.0)

    def test_partial_span_scores_between_zero_and_one(self):
        covered = span_coverage(hits("the laws of the state of delaware"), CLAUSE)
        self.assertGreater(covered, 0.5)
        self.assertLess(covered, 1.0)

    def test_unrelated_text_is_zero(self):
        self.assertEqual(span_coverage(hits("no shared wording at all"), CLAUSE), 0.0)

    def test_best_hit_wins(self):
        self.assertEqual(span_coverage(hits("nothing here", CLAUSE), CLAUSE), 1.0)


class SummariseSpanTests(unittest.TestCase):
    def rows(self):
        return [
            {"span_rank": 1, "span_coverage": 1.0, "doc_rank": 1, "page_rank": 1},
            {"span_rank": 40, "span_coverage": 0.8, "doc_rank": 2, "page_rank": 5},
            {"span_rank": None, "span_coverage": 0.4, "doc_rank": 3, "page_rank": 7},
            {"span_rank": None, "span_coverage": 0.0, "doc_rank": 4, "page_rank": None},
            {"span_rank": None, "span_coverage": 0.0, "doc_rank": None, "page_rank": None},
        ]

    def test_recall_mrr_and_conditional_rates(self):
        metrics = summarise_spans(self.rows(), ks=(1, 40))
        self.assertEqual(metrics["span_recall@1"], 0.2)
        self.assertEqual(metrics["span_recall@40"], 0.4)
        self.assertEqual(metrics["span_mrr@40"], round((1.0 + 1 / 40) / 5, 4))
        self.assertEqual(metrics["span_coverage@40"], 0.44)
        # four items identified a contract; two of them carried the span
        self.assertEqual(metrics["span_recall_given_doc@40"], 0.5)
        # three items hit the page; two of them carried the span
        self.assertEqual(metrics["span_recall_given_page@40"], 0.6667)

    def test_pre_d34_rows_yield_nothing(self):
        self.assertEqual(summarise_spans([{"page_rank": 1}]), {})

    def test_conditional_rates_are_none_without_a_denominator(self):
        metrics = summarise_spans(
            [{"span_rank": None, "span_coverage": 0.0, "doc_rank": None, "page_rank": None}],
            ks=(8,),
        )
        self.assertIsNone(metrics["span_recall_given_doc@8"])
        self.assertIsNone(metrics["span_recall_given_page@8"])


class MergeWindowsTests(unittest.TestCase):
    def test_removes_the_shared_overlap(self):
        self.assertEqual(merge_windows(["a b c d", "c d e f"]), "a b c d e f")

    def test_disjoint_windows_keep_a_separator(self):
        self.assertEqual(merge_windows(["a b", "c d"]), "a b c d")

    def test_single_window_is_unchanged(self):
        self.assertEqual(merge_windows(["only window"]), "only window")


class ClassifyTests(unittest.TestCase):
    def test_hit_wins(self):
        self.assertEqual(
            classify(
                span_hit=True,
                span_in_one_chunk=True,
                span_in_page_text=True,
                span_splits_pages=False,
                doc_in_topk=True,
            ),
            "span_hit",
        )

    def test_absent_span_blames_the_gold_set(self):
        self.assertEqual(
            classify(
                span_hit=False,
                span_in_one_chunk=False,
                span_in_page_text=False,
                span_splits_pages=False,
                doc_in_topk=False,
            ),
            "gold_span_absent",
        )

    def test_page_break_is_chunking(self):
        self.assertEqual(
            classify(
                span_hit=False,
                span_in_one_chunk=False,
                span_in_page_text=False,
                span_splits_pages=True,
                doc_in_topk=False,
            ),
            "page_boundary",
        )

    def test_window_cut_is_chunking(self):
        self.assertEqual(
            classify(
                span_hit=False,
                span_in_one_chunk=False,
                span_in_page_text=True,
                span_splits_pages=False,
                doc_in_topk=True,
            ),
            "chunk_boundary",
        )

    def test_missing_contract_is_stage_one(self):
        self.assertEqual(
            classify(
                span_hit=False,
                span_in_one_chunk=True,
                span_in_page_text=True,
                span_splits_pages=False,
                doc_in_topk=False,
            ),
            "wrong_contract",
        )

    def test_span_chunk_pushed_out_by_other_contracts_is_crowding(self):
        self.assertEqual(
            classify(
                span_hit=False,
                span_in_one_chunk=True,
                span_in_page_text=True,
                span_splits_pages=False,
                doc_in_topk=True,
            ),
            "contract_crowding",
        )


class CoverageOfTests(unittest.TestCase):
    """The taxonomy's ceiling check and the per-run metric share this grader (D34)."""

    def test_split_span_is_partial(self):
        self.assertLess(coverage_of(["the laws of the state", "delaware govern this agreement"], CLAUSE), 1.0)

    def test_single_chunk_span_is_full(self):
        self.assertEqual(coverage_of([CLAUSE], CLAUSE), 1.0)

    def test_matches_the_hit_level_metric(self):
        texts = ["nothing here", CLAUSE, "the laws of delaware"]
        self.assertEqual(coverage_of(texts, CLAUSE), span_coverage(hits(*texts), CLAUSE))


if __name__ == "__main__":
    unittest.main()
