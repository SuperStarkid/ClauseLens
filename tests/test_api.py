"""Contract test for the `POST /ask` response: the field set is fixed (section 4)."""

from __future__ import annotations

import unittest

from pydantic import ValidationError

from packages.core.generate import generate_answer
from packages.core.models.stub import StubModel
from services.api.app import AskResponse, Citation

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

SECTION_4_FIELDS = {
    "question",
    "k",
    "retrieval_ms",
    "generation_ms",
    "answer",
    "answer_model",
    "prompt_version",
    "cited_ranks",
    "grounded",
    "answer_error",
    "citations",
}


class AskResponseContractTests(unittest.TestCase):
    def test_field_set_equals_specification(self):
        self.assertEqual(set(AskResponse.model_fields), SECTION_4_FIELDS)

    def test_stub_answer_serialises_to_contract_keys(self):
        answer = generate_answer(
            "q", HITS, model=StubModel('{"answer":"Answer.","citations":[2]}')
        )
        response = AskResponse(
            question="q",
            k=2,
            retrieval_ms=1,
            generation_ms=0,
            answer=answer.text,
            answer_model=answer.model,
            prompt_version=answer.prompt_version,
            cited_ranks=answer.cited_ranks,
            grounded=answer.grounded,
            answer_error=None,
            citations=[Citation(rank=rank, **hit) for rank, hit in enumerate(HITS, start=1)],
        )
        self.assertEqual(set(response.model_dump()), SECTION_4_FIELDS)
        self.assertEqual(response.cited_ranks, [2])

    def test_missing_required_field_is_rejected(self):
        with self.assertRaises(ValidationError):
            AskResponse(question="q", k=2, retrieval_ms=1)


if __name__ == "__main__":
    unittest.main()
