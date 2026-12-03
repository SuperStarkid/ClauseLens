"""Failure taxonomy for retrieval misses, plus the chunking ceiling on the span metric (D34).

`recall@k` asks whether a retrieved chunk cites the gold page. That is satisfiable by any chunk
from the page, including boilerplate, so it cannot say which of three different things went
wrong: the retriever found the wrong contract, the chunker never put the clause in one chunk,
or the gold annotation is not in the extracted text at all. This tool answers that for a run file
by checking the gold span against the chunk corpus directly -- no model call, no quota, no new
retrieval.

Facts gathered per gold item:

- `span_rank` -- rank in the run's top-k of the first chunk whose text contains the span (D34);
- `span_in_one_chunk` -- does **any** chunk of the gold contract contain the span verbatim?
  This is the chunking ceiling: `span_recall@k` can never exceed the share of items answering yes;
- `span_in_page_text` -- does the expected page's reconstructed text contain the span? When yes
  but no single chunk does, a window boundary cut it (chunking, not retrieval);
- `span_splits_pages` -- does a long prefix sit on the expected page and a long suffix on the next
  page? Windows never cross a page boundary by construction (`services/ingest/chunk.py`), so a
  clause continued over a page break can never be one chunk (chunking, not retrieval);
- `doc_rank` -- rank of the first chunk from the gold contract (from the run file).

Buckets, first match wins, ordered by which fix would help:

| bucket | condition | the next fix is |
|---|---|---|
| `span_hit` | a span-bearing chunk is in the top k | nothing; this item is a hit |
| `gold_span_absent` | span in no chunk and in no page text | the gold set: the annotation is not verbatim in the extracted text |
| `page_boundary` | clause runs over a page break | chunking: allow windows across pages |
| `chunk_boundary` | span on one page, split between windows | chunking: window size / overlap |
| `wrong_contract` | span in one chunk, contract not in top k | stage 1: contract identification |
| `contract_crowding` | span chunk exists in the right contract, contract is in top k, span chunk is not | stage 1: the contract ranked too late to leave a slot for its clause |

The last bucket is not a chunk-ranking verdict: the pool is exactly k, so reordering the same k
slots could only trade one contract's chunk for another's. A scoped run (`--scope scoped`) is the
probe that separates the two -- if the same item is a span hit with the contract known, the
contract entered the list too late, which is a stage-one outcome (D34).

`page_text` is reconstructed by merging each page's overlapping windows back together
(`merge_windows`). Chunk text is an exact substring of the page, so the merge is exact rather
than a guess; joining window texts naively would insert a backwards jump at every window seam
and report a false split.

Pass `--windows-cross-pages` for a corpus cut across page breaks (D35). Page text cannot be
rebuilt from a window that carries two pages, so the text check becomes document-level
(`span_in_doc_text`) and `page_boundary` cannot occur: a span is either in one chunk, cut by a
window edge, or absent from the extracted text. The `page` columns in the report name the page
of a chunk's first word in that corpus and are not comparable with page-exact corpora.

Usage:
    uv run python -m services.eval.diagnose_spans --run docs/runs/20261202T175117Z-sixtype-retrieval.json
    uv run python -m services.eval.diagnose_spans --run docs/runs/... --json docs/runs/<stamp>-span-taxonomy.json
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.core import db
from packages.core.text import normalise
from services.eval.metrics import coverage_of

REPO = Path(__file__).resolve().parents[2]
GOLD_PATH = REPO / "datasets" / "gold-extractive.jsonl"
MIN_PAGE_FRAGMENT = 40  # normalised characters of a span that must sit on each side of a break
SPAN_OVERLAP_CHARS = 600  # longer than any window's 50-token overlap, so the merge is exact

BUCKETS = (
    "span_hit",
    "gold_span_absent",
    "page_boundary",
    "chunk_boundary",
    "wrong_contract",
    "contract_crowding",
)
NEXT_FIX = {
    "span_hit": "none - the clause itself was retrieved",
    "gold_span_absent": "gold set - the annotated span is not verbatim in the extracted text",
    "page_boundary": "chunking - windows never cross a page boundary",
    "chunk_boundary": "chunking - window size or overlap cuts the clause",
    "wrong_contract": "stage 1 - contract identification",
    "contract_crowding": "stage 1 - contract ranked too late for its clause to fit",
}


def merge_windows(texts: Sequence[str]) -> str:
    """Rebuild a page from its overlapping windows by removing the shared text at each seam.

    Each chunk is an exact substring of the page (`services/ingest/chunk.py`), so the longest
    suffix of the merged text that is also a prefix of the next window is exactly the overlap.
    A window whose overlap is longer than `SPAN_OVERLAP_CHARS` would be missed, which is why that
    constant sits above the 50-token default; a missing overlap only adds a space, never text.
    """
    merged = ""
    for text in texts:
        if not text:
            continue
        if not merged:
            merged = text
            continue
        limit = min(len(merged), len(text), SPAN_OVERLAP_CHARS)
        overlap = 0
        for size in range(limit, 0, -1):
            if merged.endswith(text[:size]):
                overlap = size
                break
        merged = merged + text[overlap:] if overlap else f"{merged} {text}"
    return merged


def _longest_fragment(needle: str, haystack: str, from_end: bool = False) -> int:
    """Longest prefix (or, with `from_end`, suffix) of `needle` that occurs in `haystack`."""
    low, high = 0, len(needle)
    while low < high:
        mid = (low + high + 1) // 2
        fragment = needle[-mid:] if from_end else needle[:mid]
        if fragment in haystack:
            low = mid
        else:
            high = mid - 1
    return low


def classify(
    *,
    span_hit: bool,
    span_in_one_chunk: bool,
    span_in_page_text: bool,
    span_splits_pages: bool,
    doc_in_topk: bool,
) -> str:
    """Assign one item to its bucket; see the table in the module docstring (D34)."""
    if span_hit:
        return "span_hit"
    if not span_in_one_chunk and not span_in_page_text and not span_splits_pages:
        return "gold_span_absent"
    if not span_in_one_chunk and span_splits_pages:
        return "page_boundary"
    if not span_in_one_chunk:
        return "chunk_boundary"
    return "contract_crowding" if doc_in_topk else "wrong_contract"


def diagnose(
    run: dict[str, Any],
    gold: dict[str, dict[str, Any]],
    conn: Any,
    hit_texts: dict[str, str],
    cross_pages: bool = False,
) -> list[dict[str, Any]]:
    """One row of facts and a bucket per gold item in the run."""
    table = run["chunk_table"]
    k = run["k"]
    doc_cache: dict[str, list[tuple[int, int, str]]] = {}
    rows: list[dict[str, Any]] = []
    for row in run["items"]:
        item = gold[row["item_id"]]
        needle = normalise(item["expected_text"])
        doc_id = item["doc_id"]
        if doc_id not in doc_cache:
            doc_cache[doc_id] = [
                (page, index, text)
                for page, index, text in conn.execute(
                    "SELECT page, chunk_index, text FROM {} WHERE doc_id = %s"
                    " ORDER BY page, chunk_index".format(table),
                    (doc_id,),
                ).fetchall()
            ]
        chunks = doc_cache[doc_id]
        expected_page = item["expected_page"]
        span_in_one_chunk = any(needle in normalise(text) for _page, _index, text in chunks)
        prefix = suffix = 0
        span_splits_pages = False
        if cross_pages:
            # A window can carry text from two pages, so page text cannot be rebuilt from the
            # chunks; merge the whole document instead. "In the text" then means in the document,
            # and a span that fails it is cut by a window edge, not by a page break.
            document_text = normalise(merge_windows([text for _page, _index, text in chunks]))
            span_in_text = bool(needle) and needle in document_text
        else:
            by_page: dict[int, list[str]] = {}
            for page, _index, text in chunks:
                by_page.setdefault(page, []).append(text)
            page_text = {page: normalise(merge_windows(texts)) for page, texts in by_page.items()}
            this_page = page_text.get(expected_page, "")
            span_in_text = bool(needle) and needle in this_page
            prefix = _longest_fragment(needle, this_page) if needle else 0
            suffix = (
                _longest_fragment(needle, page_text.get(expected_page + 1, ""), from_end=True)
                if needle
                else 0
            )
            span_splits_pages = (
                not span_in_one_chunk
                and prefix >= MIN_PAGE_FRAGMENT
                and suffix >= MIN_PAGE_FRAGMENT
                and prefix + suffix >= len(needle) * 0.5
            )
        span_hits = [
            hit["rank"]
            for hit in row.get("hits") or []
            if needle in normalise(hit_texts.get(hit["chunk_id"], ""))
        ]
        span_hit = bool(span_hits)
        doc_in_topk = row.get("doc_rank") is not None and row["doc_rank"] <= k
        bucket = classify(
            span_hit=span_hit,
            span_in_one_chunk=span_in_one_chunk,
            span_in_page_text=span_in_text,
            span_splits_pages=span_splits_pages,
            doc_in_topk=doc_in_topk,
        )
        facts = {
            "item_id": row["item_id"],
            "clause": item["clause"],
            "expected_page": expected_page,
            "span_tokens": len(needle.split()),
            "doc_rank": row.get("doc_rank"),
            "page_rank": row.get("page_rank"),
            "span_rank": row.get("span_rank", span_hits[0] if span_hits else None),
            "span_in_one_chunk": span_in_one_chunk,
            "span_in_page_text": span_in_text,
            "span_splits_pages": span_splits_pages,
            "span_page_prefix_chars": prefix,
            "span_next_page_suffix_chars": suffix,
            "best_coverage": coverage_of(
                [text for _page, _index, text in chunks], item["expected_text"]
            ),
            "bucket": bucket,
            "next_fix": NEXT_FIX[bucket],
        }
        if cross_pages:
            # The check was document-level, so name the field for what it measured.
            facts["span_in_doc_text"] = facts.pop("span_in_page_text")
        rows.append(facts)
    return rows


def summarise(rows: Sequence[dict[str, Any]], k: int) -> dict[str, Any]:
    """Bucket counts, the chunking ceiling and the page-level overlap of each bucket."""
    if not rows:
        raise ValueError("no items to diagnose")
    counts = {bucket: sum(1 for row in rows if row["bucket"] == bucket) for bucket in BUCKETS}
    indexed = sum(1 for row in rows if row["span_in_one_chunk"])
    return {
        "items": len(rows),
        "k": k,
        "span_ceiling": round(indexed / len(rows), 4),
        "span_ceiling_note": (
            "share of items whose span is contained in one chunk of the gold contract; "
            "span_recall@k cannot exceed it, and every item above it needs a chunking or gold-set "
            "fix before retrieval can be measured on it"
        ),
        "buckets": counts,
        "page_hit_by_bucket": {
            bucket: sum(
                1
                for row in rows
                if row["bucket"] == bucket
                and row["page_rank"] is not None
                and row["page_rank"] <= k
            )
            for bucket in BUCKETS
        },
        "span_misses": len(rows) - counts["span_hit"],
    }


def print_report(rows: Sequence[dict[str, Any]], summary: dict[str, Any]) -> None:
    print(
        f"{'item':5s} {'clause':28s} {'pg':>3s} {'doc':>4s} {'page':>4s} {'span':>4s}"
        f" {'cover':>5s}  bucket"
    )
    for row in rows:
        def fmt(value: int | None) -> str:
            return "-" if value is None else str(value)

        print(
            f"{row['item_id']:5s} {row['clause']:28s} {row['expected_page']:3d}"
            f" {fmt(row['doc_rank']):>4s} {fmt(row['page_rank']):>4s}"
            f" {fmt(row['span_rank']):>4s} {row['best_coverage']:5.3f}  {row['bucket']}"
        )
    print(f"\n{summary['items']} items at k={summary['k']}; {summary['span_misses']} span miss(es)")
    print(
        f"chunking ceiling on span_recall: {summary['span_ceiling']:.4f}"
        f" ({round(summary['span_ceiling'] * summary['items'])}/{summary['items']} spans fit in one chunk)"
    )
    print("\nbucket                             items  page_hit@k  next fix")
    for bucket in BUCKETS:
        count = summary["buckets"][bucket]
        if not count:
            continue
        print(
            f"{bucket:34s} {count:5d} {summary['page_hit_by_bucket'][bucket]:11d}  "
            f"{NEXT_FIX[bucket]}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", required=True, metavar="PATH", help="retrieval run file to diagnose")
    parser.add_argument(
        "--json", metavar="PATH", help="write the per-item facts and summary to this file"
    )
    parser.add_argument(
        "--windows-cross-pages",
        action="store_true",
        help="the run's corpus was cut across page breaks (D35): check the span against the merged "
        "document text, since page text cannot be rebuilt from a window that carries two pages",
    )
    args = parser.parse_args(argv)

    run = json.loads(Path(args.run).read_text(encoding="utf-8"))
    if run.get("mode") != "retrieval":
        raise SystemExit(
            f"{args.run} is a {run.get('mode')!r} run; the taxonomy diagnoses retrieved chunks, "
            "so it needs --mode retrieval"
        )
    table = run.get("chunk_table")
    if table not in db.TABLES:
        raise SystemExit(f"run file names chunk table {table!r}, not one of {db.TABLES}")

    gold = {
        item["item_id"]: item
        for item in map(
            json.loads, GOLD_PATH.read_text(encoding="utf-8").splitlines()
        )
        if item
    }
    unknown = [row["item_id"] for row in run["items"] if row["item_id"] not in gold]
    if unknown:
        raise SystemExit(f"run items not in the current gold set: {', '.join(unknown)}")

    conn = db.connect()
    try:
        chunk_ids = sorted(
            {hit["chunk_id"] for row in run["items"] for hit in row.get("hits") or []}
        )
        hit_texts: dict[str, str] = {}
        for start in range(0, len(chunk_ids), 200):
            batch = chunk_ids[start : start + 200]
            hit_texts.update(
                {
                    chunk_id: text
                    for chunk_id, text in conn.execute(
                        "SELECT chunk_id, text FROM {} WHERE chunk_id = ANY(%s)".format(table),
                        (batch,),
                    ).fetchall()
                }
            )
        rows = diagnose(run, gold, conn, hit_texts, cross_pages=args.windows_cross_pages)
    finally:
        conn.close()

    missing_text = sum(
        1
        for row in run["items"]
        for hit in row.get("hits") or []
        if hit["chunk_id"] not in hit_texts
    )
    if missing_text:
        print(
            f"WARNING: {missing_text} retrieved chunk id(s) are not in {table}; "
            "their span check would be a false miss."
        )

    summary = summarise(rows, run["k"])
    print_report(rows, summary)

    if args.json:
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "tool": "services/eval/diagnose_spans.py",
                    "diagnosed_run": str(Path(args.run)),
                    "run_tag": run.get("tag"),
                    "gold_sha256": run.get("gold", {}).get("sha256"),
                    "ran_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                    "chunk_table": table,
                    "summary": summary,
                    "items": rows,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"\nwrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
