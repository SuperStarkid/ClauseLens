"""Known-answer tests for page-crossing windows (D35): no tokenizer, no database.

The windowing geometry is what changed, so the tokenizer is replaced with one token per word and
the token counter with a word count; the arithmetic under test is which words land in which window
and which page that window is filed under.
"""

from __future__ import annotations

import unittest
from unittest import mock

from services.ingest.chunk import apply_min_size, chunk_page, chunk_pages_across_breaks


def _one_token_per_word(text: str, words: list[tuple[int, int]], model: str) -> list[int]:
    return [1] * len(words)


def _count_words(text: str, model: str) -> int:
    return len(text.split())


def _patch(cls):
    cls = mock.patch("services.ingest.chunk.tokens.count", _count_words)(cls)
    return mock.patch("services.ingest.chunk._tokens_per_word", _one_token_per_word)(cls)


@_patch
class AcrossBreakTests(unittest.TestCase):
    def test_window_can_span_a_page_break(self):
        pages = [(1, "a b c d e f"), (2, "g h i j k l")]
        chunks = chunk_pages_across_breaks("doc", pages, max_tokens=10, overlap=1)
        self.assertEqual(chunks[0].text, "a b c d e f\ng h")
        # a window that starts on page 1 is filed under page 1, even though it ends on page 2
        self.assertEqual(chunks[0].page, 1)

    def test_page_windows_never_cross(self):
        chunks = chunk_page("doc", 1, "a b c d e f g h", max_tokens=6, overlap=1) + chunk_page(
            "doc", 2, "i j k l", max_tokens=6, overlap=1
        )
        self.assertTrue(all("\n" not in chunk.text for chunk in chunks))
        self.assertEqual([chunk.page for chunk in chunks], [1, 1, 1, 2])

    def test_text_is_a_substring_of_the_joined_pages(self):
        pages = [(1, "alpha beta gamma"), (2, "delta epsilon zeta")]
        text = "\n".join(page for _number, page in pages)
        chunks = chunk_pages_across_breaks("doc", pages, max_tokens=6, overlap=1)
        self.assertTrue(chunks)
        for chunk in chunks:
            self.assertIn(chunk.text, text)

    def test_ids_are_unique_and_indices_sequential(self):
        pages = [(1, "a b c d"), (2, "e f g h"), (3, "i j k l")]
        chunks = chunk_pages_across_breaks("doc", pages, max_tokens=6, overlap=1)
        self.assertEqual([chunk.chunk_index for chunk in chunks], list(range(len(chunks))))
        self.assertEqual(len({chunk.chunk_id for chunk in chunks}), len(chunks))

    def test_no_chunk_exceeds_the_token_ceiling(self):
        pages = [(1, "a b c d e f g h i j" * 4)]
        chunks = chunk_pages_across_breaks("doc", pages, max_tokens=8, overlap=2)
        self.assertTrue(all(chunk.tokens <= 8 for chunk in chunks))

    def test_empty_pages_yield_nothing(self):
        self.assertEqual(chunk_pages_across_breaks("doc", [(1, ""), (2, "   ")]), [])


@_patch
class MinSizeGroupingTests(unittest.TestCase):
    def test_short_document_is_kept_when_grouped_by_document(self):
        pages = [(1, "a b c"), (2, "d e f")]
        chunks = chunk_pages_across_breaks("doc", pages, max_tokens=10, overlap=1)
        kept, dropped = apply_min_size(chunks, min_word_pieces=50, by_page=False)
        self.assertEqual(len(kept), len(chunks))
        self.assertEqual(dropped, [])

    def test_page_grouping_exempts_a_page_with_one_window(self):
        chunks = chunk_page("doc", 1, "a b c", max_tokens=10, overlap=1)
        kept, dropped = apply_min_size(chunks, min_word_pieces=50, by_page=True)
        self.assertEqual((len(kept), len(dropped)), (1, 0))

    def test_page_grouping_drops_a_short_tail_on_a_multi_window_page(self):
        # 6 words at budget 4 and overlap 1 gives windows of 4 and 3 words
        chunks = chunk_page("doc", 1, "a b c d e f", max_tokens=6, overlap=1)
        self.assertEqual([chunk.word_pieces for chunk in chunks], [4, 3])
        kept, dropped = apply_min_size(chunks, min_word_pieces=4, by_page=True)
        self.assertEqual((len(kept), len(dropped)), (1, 1))


if __name__ == "__main__":
    unittest.main()
