"""Known-answer tests for citation support: splitting and aggregation.

The support model is replaced by a fake, and the chunk text lookup by a fake, so
the counting logic runs with no database and no cross-encoder.
"""

from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

# The module imports sentence_transformers at top level. These tests never use the
# cross-encoder, so a stub is installed only while the module imports, and the
# real module (if any) is restored afterwards. No fake stays in sys.modules.
_fake_st = types.ModuleType("sentence_transformers")


class _UnusedCrossEncoder:  # pragma: no cover - instantiation would be a test bug
    def __init__(self, *args, **kwargs):
        raise AssertionError("the offline suite must not load a cross-encoder")


_fake_st.CrossEncoder = _UnusedCrossEncoder

with mock.patch.dict(sys.modules, {"sentence_transformers": _fake_st}):
    from services.eval import regrade_citations
    from services.eval.regrade_citations import split_sentences


class SplitSentencesTests(unittest.TestCase):
    def test_two_sentences(self):
        self.assertEqual(
            split_sentences("The law is Delaware law. It applies here."),
            ["The law is Delaware law.", "It applies here."],
        )

    def test_bullets_are_separate_claims(self):
        self.assertEqual(split_sentences("A - B - C."), ["A", "B", "C."])

    def test_hyphenated_word_is_not_split(self):
        self.assertEqual(
            split_sentences("non-renewal applies. It stays."),
            ["non-renewal applies.", "It stays."],
        )

    def test_lowercase_after_period_is_not_split(self):
        self.assertEqual(split_sentences("e.g. this stays one unit"), ["e.g. this stays one unit"])

    def test_digit_starts_a_new_sentence(self):
        self.assertEqual(split_sentences("Section 3. 2 parties."), ["Section 3.", "2 parties."])

    def test_empty_and_whitespace(self):
        self.assertEqual(split_sentences(""), [])
        self.assertEqual(split_sentences("   \n "), [])


class _FakeVerifier:
    threshold = 0.5

    def __init__(self, scores):
        self._scores = scores

    def score(self, pairs):
        return self._scores[: len(pairs)]


RUN = {
    "tag": "unit",
    "mode": "retrieval",
    "k": 2,
    "chunk_table": "chunks_clause",
    "generation": {"model": "stub-v1"},
    "items": [
        {
            "item_id": "i1",
            "answer": "A. B.",
            "hits": [{"chunk_id": "c1"}, {"chunk_id": "c2"}],
            "cited_ranks": [1, 2],
            "grounded": True,
        },
        {
            "item_id": "i2",
            "answer": "C.",
            "hits": [{"chunk_id": "c3"}],
            "cited_ranks": [1],
            "grounded": True,
        },
    ],
}


class VerifyRunTests(unittest.TestCase):
    def _report(self, payload, scores):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with mock.patch.object(
                regrade_citations.db,
                "chunk_texts",
                return_value={"c1": "p1", "c2": "p2", "c3": "p3"},
            ):
                return regrade_citations.verify_run(
                    path, {"i1": "A.", "i2": "C."}, _FakeVerifier(scores), object()
                )

    def test_counts_and_rates(self):
        report = self._report(RUN, [0.9, 0.1, 0.2, 0.8, 0.4])
        metrics = report["metrics"]
        self.assertEqual(metrics["answered"], 2)
        self.assertEqual(metrics["items_total"], 2)
        self.assertEqual(metrics["sentences"], 3)
        self.assertEqual(metrics["supported_sentences"], 2)
        self.assertEqual(metrics["citation_sentence_support_rate"], 0.6667)
        self.assertEqual(metrics["supported_answers"], 1)
        self.assertEqual(metrics["citation_answer_support_rate"], 0.5)
        self.assertEqual(metrics["cited_pairs"], 5)
        self.assertEqual(metrics["supported_pairs"], 2)
        self.assertEqual(metrics["citation_pair_support_rate"], 0.4)

    def test_answer_span_f1_per_item(self):
        report = self._report(RUN, [0.9, 0.1, 0.2, 0.8, 0.4])
        self.assertEqual(report["items"][0]["answer_span_f1"], 0.6667)
        self.assertEqual(report["items"][1]["answer_span_f1"], 1.0)
        self.assertIsNotNone(report["metrics"]["answer_span_f1"])

    def test_no_answered_items_yield_undefined_rates(self):
        payload = {**RUN, "items": [{**RUN["items"][0], "answer": ""}]}
        metrics = self._report(payload, [])["metrics"]
        self.assertEqual(metrics["answered"], 0)
        self.assertIsNone(metrics["citation_sentence_support_rate"])
        self.assertIsNone(metrics["citation_answer_support_rate"])
        self.assertIsNone(metrics["citation_pair_support_rate"])
        self.assertIsNone(metrics["answer_span_f1"])


if __name__ == "__main__":
    unittest.main()
