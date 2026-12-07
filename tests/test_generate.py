"""Known-answer tests for the pure generation functions (no model call)."""

from __future__ import annotations

import unittest

from packages.core.generate import (
    PROMPT_VERSION,
    build_prompt,
    generate_answer,
    parse_model_json,
    render_prompt,
)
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


class ParseModelJsonTests(unittest.TestCase):
    def test_exact_answer_and_coerced_citations(self):
        answer, ranks = parse_model_json(
            '{"answer":"  Delaware   law applies. ","citations":[1,"2",2,0,99]}'
        )
        self.assertEqual(answer, "Delaware law applies.")
        self.assertEqual(ranks, [1, 2, 2, 0, 99])

    def test_boolean_citation_is_skipped(self):
        _, ranks = parse_model_json('{"answer":"ok","citations":[true,2]}')
        self.assertEqual(ranks, [2])

    def test_non_numeric_citation_is_skipped(self):
        _, ranks = parse_model_json('{"answer":"ok","citations":[1,"x",null,2]}')
        self.assertEqual(ranks, [1, 2])

    def test_non_array_citations_raise(self):
        for raw in ("1", '"12"', '{"1": true}', "null"):
            with self.subTest(raw=raw), self.assertRaisesRegex(ModelError, "must be an array"):
                parse_model_json(f'{{"answer":"ok","citations":{raw}}}')

    def test_fractional_and_nonfinite_citations_are_skipped(self):
        _, ranks = parse_model_json('{"answer":"ok","citations":[1.9,2.0,1e999]}')
        self.assertEqual(ranks, [2])

    def test_text_before_json_is_tolerated(self):
        answer, ranks = parse_model_json('Answer follows.\n{"answer":"ok","citations":[1]}')
        self.assertEqual((answer, ranks), ("ok", [1]))

    def test_missing_answer_raises(self):
        with self.assertRaises(ModelError):
            parse_model_json('{"citations":[1]}')

    def test_no_json_raises(self):
        with self.assertRaises(ModelError):
            parse_model_json("no json here")

    def test_non_object_json_raises(self):
        with self.assertRaises(ModelError):
            parse_model_json("[1,2]")


class BuildPromptTests(unittest.TestCase):
    def test_numbering_and_labels(self):
        prompt = build_prompt("  what   law  ", HITS)
        self.assertIn("Question: what law", prompt)
        self.assertIn("[1] doc_id=d1 page=1 chunk=0", prompt)
        self.assertIn("[2] doc_id=d2 page=2 chunk=3", prompt)
        self.assertIn("alpha beta", prompt)
        self.assertTrue(prompt.endswith("JSON answer:"))

    def test_budget_truncates_and_stops(self):
        prompt = build_prompt("q", HITS, max_chars=5)
        self.assertIn("[1] doc_id=d1 page=1 chunk=0", prompt)
        self.assertIn("alpha ...", prompt)
        self.assertNotIn("[2]", prompt)

    def test_zero_budget_keeps_no_passages(self):
        prompt = build_prompt("q", HITS, max_chars=0)
        self.assertNotIn("[1]", prompt)
        self.assertNotIn("alpha", prompt)


class GenerateAnswerTests(unittest.TestCase):
    def test_stub_answer_filters_invalid_ranks(self):
        model = StubModel('{"answer":"Answer.","citations":[2,2,9,0]}')
        answer = generate_answer("q", HITS, model=model)
        self.assertEqual(answer.text, "Answer.")
        self.assertEqual(answer.cited_ranks, [2])
        self.assertTrue(answer.grounded)
        self.assertEqual(answer.model, "stub-v1")
        self.assertEqual(answer.prompt_version, PROMPT_VERSION)

    def test_empty_hits_raise(self):
        with self.assertRaises(ModelError):
            generate_answer("q", [], model=StubModel('{"answer":"x","citations":[1]}'))

    def test_model_cannot_cite_a_passage_omitted_from_the_prompt(self):
        model = StubModel('{"answer":"Answer.","citations":[2]}')
        prompt = render_prompt("q", HITS, max_chars=5)
        answer = generate_answer("q", HITS, model=model, prompt=prompt)
        self.assertEqual(answer.cited_ranks, [])
        self.assertFalse(answer.grounded)


if __name__ == "__main__":
    unittest.main()
