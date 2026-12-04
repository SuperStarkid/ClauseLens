"""Known-answer tests for read-time neighbour-window expansion (no database, no network)."""

from __future__ import annotations

import unittest
from unittest import mock

from packages.core import db, retrieve


def _hit(chunk_id: str, doc_id: str = "d", page: int = 1, index: int = 2) -> dict[str, object]:
    return {
        "chunk_id": chunk_id,
        "doc_id": doc_id,
        "page": page,
        "chunk_index": index,
        "score": 0.5,
        "text": "self",
        "token_count": 100,
    }


def _row(
    parent: str,
    chunk_id: str,
    index: int,
    text: str,
    doc_id: str = "d",
    page: int = 1,
) -> dict[str, object]:
    return {
        "parent_id": parent,
        "chunk_id": chunk_id,
        "doc_id": doc_id,
        "page": page,
        "chunk_index": index,
        "text": text,
        "token_count": len(text.split()),
    }


class MergeTests(unittest.TestCase):
    def test_shared_window_overlap_is_removed(self):
        # Adjacent windows repeat their boundary text; the merge must read as the source passage.
        self.assertEqual(
            retrieve._merge_texts(
                [
                    "consideration payment obligations survive termination clause",
                    "survive termination clause notwithstanding any other provision",
                ]
            ),
            "consideration payment obligations survive termination clause notwithstanding any "
            "other provision",
        )

    def test_disjoint_texts_are_joined_with_one_space(self):
        self.assertEqual(retrieve._merge_texts(["page one", "page two"]), "page one page two")

    def test_a_fully_contained_next_text_adds_nothing(self):
        self.assertEqual(
            retrieve._merge_texts(
                [
                    "consideration payment obligations survive termination clause",
                    "survive termination clause",
                ]
            ),
            "consideration payment obligations survive termination clause",
        )

    def test_a_short_coincidental_match_is_not_removed(self):
        # "aa" is below the 20-character floor, so nothing is treated as overlap.
        self.assertEqual(retrieve._merge_texts(["aaa", "aa bbb"]), "aaa aa bbb")


class ExpansionTests(unittest.TestCase):
    def expand(self, selected, rows, radius=1):
        with (
            mock.patch.object(retrieve, "retrieve", return_value=selected),
            mock.patch.object(db, "chunk_neighbourhood", return_value=rows),
            mock.patch.object(retrieve, "_passage_tokens", side_effect=lambda text: len(text.split())),
        ):
            return retrieve.retrieve_expanded(
                "q", ["d"], k=len(selected), conn=object(), table="chunks", radius=radius
            )

    def test_text_carries_predecessor_self_and_successor_in_order(self):
        hits = self.expand(
            [_hit("d:p1:c2")],
            [
                _row("d:p1:c2", "d:p1:c1", 1, "before"),
                _row("d:p1:c2", "d:p1:c2", 2, "self"),
                _row("d:p1:c2", "d:p1:c3", 3, "after"),
            ],
        )
        self.assertEqual(hits[0]["text"], "before self after")

    def test_token_count_is_measured_on_the_merged_text(self):
        hits = self.expand(
            [_hit("d:p1:c2")],
            [
                _row("d:p1:c2", "d:p1:c1", 1, "before words"),
                _row("d:p1:c2", "d:p1:c2", 2, "self"),
                _row("d:p1:c2", "d:p1:c3", 3, "after"),
            ],
        )
        self.assertEqual(hits[0]["token_count"], 4)

    def test_page_score_and_chunk_id_stay_the_selected_slots(self):
        hits = self.expand(
            [_hit("d:p1:c2", page=7)],
            [
                _row("d:p1:c2", "d:p1:c1", 1, "before", page=6),
                _row("d:p1:c2", "d:p1:c2", 2, "self", page=7),
                _row("d:p1:c2", "d:p1:c3", 3, "after", page=7),
            ],
        )
        self.assertEqual(hits[0]["page"], 7)
        self.assertEqual(hits[0]["score"], 0.5)
        self.assertEqual(hits[0]["chunk_id"], "d:p1:c2")

    def test_one_row_per_selected_hit_and_order_is_kept(self):
        selected = [_hit("d:p1:c2"), _hit("d:p1:c3", index=3)]
        rows = [
            _row("d:p1:c2", "d:p1:c2", 2, "self"),
            _row("d:p1:c2", "d:p1:c3", 3, "after"),
            _row("d:p1:c3", "d:p1:c2", 2, "self"),
            _row("d:p1:c3", "d:p1:c3", 3, "after"),
        ]
        hits = self.expand(selected, rows)
        self.assertEqual([hit["chunk_id"] for hit in hits], ["d:p1:c2", "d:p1:c3"])
        self.assertEqual(hits[1]["text"], "self after")

    def test_a_slot_with_no_neighbour_rows_is_returned_as_selected(self):
        hits = self.expand([_hit("d:p1:c9")], [])
        self.assertEqual(hits[0]["text"], "self")
        self.assertEqual(hits[0]["token_count"], 100)
        self.assertNotIn("expand_from", hits[0])

    def test_radius_zero_returns_the_selection_without_a_neighbour_query(self):
        selected = [_hit("d:p1:c2")]
        with (
            mock.patch.object(retrieve, "retrieve", return_value=selected),
            mock.patch.object(db, "chunk_neighbourhood") as neighbourhood,
        ):
            hits = retrieve.retrieve_expanded(
                "q", ["d"], k=1, conn=object(), table="chunks", radius=0
            )
        self.assertEqual(hits, selected)
        neighbourhood.assert_not_called()

    def test_expansion_reports_its_provenance(self):
        hits = self.expand(
            [_hit("d:p1:c2")],
            [
                _row("d:p1:c2", "d:p1:c1", 1, "before"),
                _row("d:p1:c2", "d:p1:c2", 2, "self"),
            ],
        )
        self.assertEqual(hits[0]["expand_from"], "d:p1:c2")
        self.assertEqual(hits[0]["expand_radius"], 1)
        self.assertEqual(hits[0]["expand_chunks"], ["d:p1:c1", "d:p1:c2"])

    def test_selection_is_restricted_to_the_candidate_set(self):
        with mock.patch.object(retrieve, "retrieve", return_value=[]) as selection:
            retrieve.retrieve_expanded(
                "q", ["a", "b"], k=40, conn=object(), table="chunks", radius=1
            )
        self.assertEqual(selection.call_args.kwargs["doc_id"], ["a", "b"])


if __name__ == "__main__":
    unittest.main()
