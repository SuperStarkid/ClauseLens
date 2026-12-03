"""Token-exact fixed-window chunking: no chunk exceeds the embedder's token limit.

Why tokens, not word pieces: the embedder truncates silently at its limit (D11), so a
window that "looked" like 500 word pieces was really ~677 tokens and 13.3% of chunk
text was never embedded. Here windows are chosen so that every chunk fits, and every
chunk's token count is re-measured after the text is cut -- a chunk that would exceed
the limit raises instead of being written.

How it works, per page: encode the page once with the real tokenizer, map each token
to the whitespace word containing it, prefix-sum tokens per word, then pick window
ends that stay within `max_tokens - 2` (the -2 is [CLS] and [SEP]). Chunk text is an
exact substring of the page, so text stays verbatim.

Deliberate consequences, worth being able to state:
1. Windows never cross a page boundary, so `page` in a citation is always exact.
   Cost: a clause split by a page break is cut in half. `chunk_pages_across_breaks` is the
   measured alternative (D35): it cuts one stream per document, so a window can carry a
   clause across a page break, at the cost of `page` naming the window's first page.
2. Overlap is now counted in tokens, so step size is uneven (it snaps to word edges)
   rather than a fixed stride.
3. A page whose only window is under the size floor is still kept -- see
   `apply_min_size`, which exempts single-chunk pages so a short page is never
   deleted from the index entirely.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass
from itertools import accumulate

from services.ingest import tokens

DEFAULT_MAX_TOKENS = tokens.MAX_TOKENS
DEFAULT_OVERLAP = 50  # tokens shared between neighbouring windows
DEFAULT_MIN = 50  # word pieces; floor applies only to pages with >1 window
SPECIAL_TOKENS = 2  # [CLS] + [SEP] that the embedder adds
WORD_RE = re.compile(r"\S+")


@dataclass(slots=True)
class Chunk:
    """A retrievable unit. `chunk_id` is stable for a given (doc, page, index)."""

    chunk_id: str
    doc_id: str
    page: int
    chunk_index: int
    text: str
    word_pieces: int
    tokens: int


def chunk_page(
    doc_id: str,
    page_number: int,
    text: str,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap: int = DEFAULT_OVERLAP,
    model: str = tokens.DEFAULT_MODEL,
) -> list[Chunk]:
    """Cut one page's text into windows that each fit inside `max_tokens`."""
    words = [(m.start(), m.end()) for m in WORD_RE.finditer(text)]
    if not words:
        return []
    spans = _span_windows(text, words, max_tokens, overlap, model, f"{doc_id} p{page_number}")
    return [
        Chunk(
            chunk_id=f"{doc_id}:p{page_number}:c{index}",
            doc_id=doc_id,
            page=page_number,
            chunk_index=index,
            text=window_text,
            word_pieces=end - start,
            tokens=measured,
        )
        for index, (start, end, window_text, measured) in enumerate(spans)
    ]


def chunk_pages_across_breaks(
    doc_id: str,
    pages: list[tuple[int, str]],
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap: int = DEFAULT_OVERLAP,
    model: str = tokens.DEFAULT_MODEL,
) -> list[Chunk]:
    """Cut a whole document as one stream, so a window may span a page break (D35).

    Pages are joined with a newline, the only character this adds to the extracted text. `page`
    is the page holding the window's first word and `chunk_index` numbers windows across the
    document, so a citation can name the page before the one a clause starts on. That is the
    trade this variant makes: a clause split by a page break becomes retrievable, and the page
    number in a citation becomes approximate.
    """
    if not pages:
        return []
    page_starts: list[int] = []
    offset = 0
    for _number, page_text in pages:
        page_starts.append(offset)
        offset += len(page_text) + 1  # the "\n" that `join` puts between pages
    text = "\n".join(page_text for _number, page_text in pages)
    words = [(m.start(), m.end()) for m in WORD_RE.finditer(text)]
    if not words:
        return []
    page_of_word = [
        pages[bisect.bisect_right(page_starts, start) - 1][0] for start, _end in words
    ]
    spans = _span_windows(text, words, max_tokens, overlap, model, f"{doc_id} (across pages)")
    return [
        Chunk(
            chunk_id=f"{doc_id}:p{page_of_word[start]}:x{index}",
            doc_id=doc_id,
            page=page_of_word[start],
            chunk_index=index,
            text=window_text,
            word_pieces=end - start,
            tokens=measured,
        )
        for index, (start, end, window_text, measured) in enumerate(spans)
    ]


def _span_windows(
    text: str,
    words: list[tuple[int, int]],
    max_tokens: int,
    overlap: int,
    model: str,
    label: str,
) -> list[tuple[int, int, str, int]]:
    """(start word, end word, text, measured tokens) for every window over one text stream."""
    budget = max_tokens - SPECIAL_TOKENS
    if overlap >= budget:
        raise ValueError(f"overlap ({overlap}) must be smaller than budget ({budget})")

    per_word = _tokens_per_word(text, words, model)
    prefix = [0, *accumulate(per_word)]  # prefix[i] = tokens in words[:i]
    total_words = len(words)

    windows: list[tuple[int, int, str, int]] = []
    start = 0
    while start < total_words:
        end = _window_end(prefix, start, budget, total_words)
        window_text = text[words[start][0] : words[end - 1][1]]
        measured = tokens.count(window_text, model)
        if measured > max_tokens:
            # Single word longer than the budget: refuse rather than silently
            # truncate. If this ever fires, cut that word at token level instead.
            raise ValueError(
                f"{label}: window starting at word {start} is "
                f"{measured} tokens, over the {max_tokens} limit"
            )
        windows.append((start, end, window_text, measured))
        if end >= total_words:
            break
        start = max(_next_start(prefix, end, overlap), start + 1)
    return windows


def chunk_document(
    doc_id: str,
    pages: list[tuple[int, str]],
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap: int = DEFAULT_OVERLAP,
    model: str = tokens.DEFAULT_MODEL,
) -> list[Chunk]:
    """Chunk every page of one document, numbering chunks per page."""
    chunks: list[Chunk] = []
    for page_number, text in pages:
        chunks.extend(chunk_page(doc_id, page_number, text, max_tokens, overlap, model))
    return chunks


def apply_min_size(
    chunks: list[Chunk],
    min_word_pieces: int = DEFAULT_MIN,
    exempt_single_page: bool = True,
    by_page: bool = True,
) -> tuple[list[Chunk], list[Chunk]]:
    """Split chunks into (kept, dropped) by a minimum word-piece floor.

    A group that produced exactly one window is always kept: it has no other chunk, so dropping
    it would delete that text from the index rather than trim a tail. With that exemption the
    floor only ever removes tiny trailing windows. Groups are pages by default; pass
    `by_page=False` for a corpus whose windows run across pages (D35), where a document is the
    group.

    Kept chunks keep their original `chunk_index`, so chunk_ids stay stable when the
    floor is later changed (indices may then have gaps; cheaper than renumbering).
    """
    if min_word_pieces <= 0:
        return list(chunks), []

    group = (lambda chunk: chunk.page) if by_page else (lambda chunk: chunk.doc_id)
    per_group: dict[object, int] = {}
    for chunk in chunks:
        key = group(chunk)
        per_group[key] = per_group.get(key, 0) + 1

    kept: list[Chunk] = []
    dropped: list[Chunk] = []
    for chunk in chunks:
        sole_in_group = exempt_single_page and per_group[group(chunk)] == 1
        if chunk.word_pieces >= min_word_pieces or sole_in_group:
            kept.append(chunk)
        else:
            dropped.append(chunk)
    return kept, dropped


def _tokens_per_word(text: str, words: list[tuple[int, int]], model: str) -> list[int]:
    """Token counts per whitespace word, by mapping tokenizer offsets onto words."""
    encoding = tokens.load(model).encode(text, add_special_tokens=False)
    word_starts = [start for start, _ in words]
    per_word = [0] * len(words)
    for token_start, _token_end in encoding.offsets:
        index = bisect.bisect_right(word_starts, token_start) - 1
        if 0 <= index < len(per_word):
            per_word[index] += 1
    return per_word


def _window_end(prefix: list[int], start: int, budget: int, total: int) -> int:
    """Largest end index whose window fits in `budget` tokens (at least start + 1)."""
    end = bisect.bisect_right(prefix, prefix[start] + budget) - 1
    return min(max(end, start + 1), total)


def _next_start(prefix: list[int], end: int, overlap: int) -> int:
    """First start index that keeps at most `overlap` tokens of shared context."""
    return bisect.bisect_left(prefix, prefix[end] - overlap)
