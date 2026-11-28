"""Offline audit: is a gold item's `expected_page` the page its span is actually on?

`recall@k` requires the exact derived page, so a page miss can mean three different things:
the span is really on another page (D7's derivation is wrong), retrieval returned the
*continuation* page of the same clause, or retrieval returned a neighbouring but different
article. This tells them apart from the extracted PDF and the stored chunks -- no model call, no
quota, no retrieval run.

For each audited item it prints where the span actually is (every page, in both sources, with a
sanity check that DB and PDF page numbering agree), then what each retrieved hit from that
document actually contains:

- `exact` -- the hit is the expected page;
- `continuation` -- adjacent page whose body starts mid-clause (a sub-item letter or lowercase
  word), i.e. the clause runs over the page break;
- `new_article` -- adjacent page whose body starts a *new* numbered article, i.e. a different
  clause that happens to sit next door;
- `other` -- neither.

The classifier ignores boilerplate by stripping the footer that repeats at the end of every
page, and the header the two neighbouring pages share, before looking at what the page opens
with. That matters: "confidential treatment requested ..." would otherwise be the first thing
on page 25 and hide the "18 termination of agreement" that follows it.

Continuation is a **heuristic** over extracted layout, not a fact: it reads "this page opens a
new numbered section" vs "this page opens mid-clause". The audit prints the verdict per hit so
a reader can disagree with it, and every item it has been run on is recorded in
`docs/results.md`.

Usage:
    uv run python -m services.eval.audit_pages --run docs/runs/20261128T192629Z-full.json
    uv run python -m services.eval.audit_pages g012 g026
    uv run python -m services.eval.audit_pages --run docs/runs/... --all
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

from packages.core import db
from packages.core.text import normalise
from services.ingest.extract import read_pages

REPO = Path(__file__).resolve().parents[2]
RAW_DIR = REPO / "data" / "raw"
GOLD_PATH = REPO / "datasets" / "gold-extractive.jsonl"
MANIFEST_PATH = REPO / "datasets" / "manifest.json"

# "18 termination of agreement", "11.2 unilateral termination" -> a new clause starts here.
NEW_SECTION = re.compile(r"^\d{1,2}(?:\.\d+)?\s+[a-z]{3,}")
# "b following the occurrence", "(b) ...", "iv ..." -> the article continues from the page before.
CONTINUATION = re.compile(r"^(?:[a-z]\s|\([a-z]\)|[ivx]{1,4}\s)")


def load_gold() -> dict[str, dict[str, Any]]:
    with GOLD_PATH.open(encoding="utf-8") as handle:
        return {item["item_id"]: item for item in map(json.loads, handle)}


def load_run(path: Path) -> dict[str, list[dict[str, Any]]]:
    run = json.loads(path.read_text(encoding="utf-8"))
    return {row["item_id"]: row.get("hits") or [] for row in run.get("items") or []}


def page_frame(page_texts: list[str]) -> str:
    """The footer repeated at the end of every page of one document (may be empty).

    Only the footer: page 1 of a contract usually carries different text, so the longest prefix
    common to *all* pages is empty even where every inner page repeats a running header. The
    header is handled per pair, in `classify`.
    """
    if len(page_texts) < 2:
        return ""
    return os.path.commonprefix([text[::-1] for text in page_texts])[::-1].strip()


def classify(neighbour: str, expected_body: str, suffix: str) -> str:
    """Does an adjacent page continue the clause, start a new section, or neither?

    Boilerplate is removed first: the document footer, then the running header the two pages
    share. `neighbour` and `expected_body` are normalised page texts of the expected page and
    the retrieved adjacent page.
    """
    body = (
        neighbour[: -len(suffix)].strip()
        if suffix and neighbour.endswith(suffix)
        else neighbour
    )
    shared = os.path.commonprefix([body, expected_body])
    if len(shared) >= 20:  # a running header, not a coincidence of a few characters
        body = body[len(shared) :].lstrip()
    if NEW_SECTION.match(body):
        return "new_section"
    if CONTINUATION.match(body):
        return "continuation"
    return "other"


def audit_item(
    item: dict[str, Any],
    hits: list[dict[str, Any]],
    doc_file: str,
    conn: Any,
) -> dict[str, Any]:
    needle = normalise(item["expected_text"])
    expected = item["expected_page"]

    pdf_pages = [normalise(page.text) for page in read_pages(RAW_DIR / doc_file)]
    db_pages = {
        page: normalise(
            " ".join(
                chunk["text"] for chunk in db.page_chunks(conn, item["doc_id"], page)
            )
        )
        for page in {expected - 1, expected, expected + 1}
    }

    suffix = page_frame(pdf_pages)
    span_pages = [index + 1 for index, text in enumerate(pdf_pages) if needle in text]
    db_span_pages = [page for page, text in db_pages.items() if needle in text]
    numbering_agrees = bool(
        db_pages.get(expected)
        and pdf_pages
        and expected <= len(pdf_pages)
        and db_pages[expected][:60] == pdf_pages[expected - 1][:60]
    )

    retrieved = []
    for hit in hits:
        if hit["doc_id"] != item["doc_id"]:
            continue
        page = hit["page"]
        if page == expected:
            verdict = "exact"
        elif abs(page - expected) == 1:
            text = db_pages.get(page)
            if text is None:
                text = normalise(
                    " ".join(
                        c["text"] for c in db.page_chunks(conn, item["doc_id"], page)
                    )
                )
            verdict = classify(text, db_pages.get(expected, ""), suffix)
        else:
            verdict = "other"
        retrieved.append(
            {
                "rank": hit["rank"],
                "page": page,
                "off_by": page - expected,
                "verdict": verdict,
                "contains_span": needle in (db_pages.get(page) or ""),
            }
        )

    return {
        "item_id": item["item_id"],
        "clause": item["clause"],
        "expected_page": expected,
        "span_chars": len(needle),
        "span_pages_pdf": span_pages,
        "span_pages_db": db_span_pages,
        "derivation_correct": span_pages == [expected] and db_span_pages == [expected],
        "page_numbering_agrees": numbering_agrees,
        "page_count": len(pdf_pages),
        "retrieved": retrieved,
    }


def print_audit(result: dict[str, Any]) -> None:
    print(f"\n{item_id_line(result)}")
    print(
        f"   expected page {result['expected_page']}  span {result['span_chars']} chars\n"
        f"   span found on PDF pages {result['span_pages_pdf']} and DB pages "
        f"{result['span_pages_db']}  -> derivation correct: "
        f"{result['derivation_correct']}  (numbering agrees: {result['page_numbering_agrees']})"
    )
    if not result["retrieved"]:
        print("   no retrieved hit from this document")
        return
    print("   retrieved hits from this document:")
    for hit in result["retrieved"]:
        offset = "exact page" if hit["off_by"] == 0 else f"page {hit['off_by']:+d}"
        print(
            f"     rank {hit['rank']}  page {hit['page']} ({offset})  "
            f"{hit['verdict']:<12} contains span: {hit['contains_span']}"
        )


def item_id_line(result: dict[str, Any]) -> str:
    return (
        f"== {result['item_id']}  {result['clause']}  doc {result['page_count']} pages"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "items", nargs="*", metavar="ITEM", help="gold item ids (e.g. g012)"
    )
    parser.add_argument(
        "--run", metavar="PATH", help="audit the page misses of this run file"
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="with --run: audit every item whose contract was found, not only page misses",
    )
    args = parser.parse_args(argv)

    gold = load_gold()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    files = {doc["doc_id"]: doc["file"] for doc in manifest["documents"]}

    hits_by_item: dict[str, list[dict[str, Any]]] = {}
    if args.run:
        hits_by_item = load_run(Path(args.run))
        if args.all:
            selected = [
                i
                for i in hits_by_item
                if any(h["doc_id"] == gold[i]["doc_id"] for h in hits_by_item[i])
            ]
        else:
            selected = [
                i
                for i, hits in hits_by_item.items()
                if any(h["doc_id"] == gold[i]["doc_id"] for h in hits)
                and not any(
                    h["doc_id"] == gold[i]["doc_id"]
                    and h["page"] == gold[i]["expected_page"]
                    for h in hits
                )
            ]
        selected.sort()
    else:
        selected = args.items

    unknown = [item_id for item_id in selected if item_id not in gold]
    if unknown:
        print(f"not in the gold set: {', '.join(unknown)}")
        return 1
    if not selected:
        print(
            "nothing to audit (pass item ids, or --run FILE for that run's page misses)"
        )
        return 1

    conn = db.connect()
    results = []
    try:
        for item_id in selected:
            item = gold[item_id]
            results.append(
                audit_item(
                    item, hits_by_item.get(item_id, []), files[item["doc_id"]], conn
                )
            )
    finally:
        conn.close()

    for result in results:
        print_audit(result)

    if hits_by_item:
        exact_total = sum(
            1
            for item_id, hits in hits_by_item.items()
            if any(
                hit["doc_id"] == gold[item_id]["doc_id"]
                and hit["page"] == gold[item_id]["expected_page"]
                for hit in hits
            )
        )
        continuation = sum(
            1
            for result in results
            if any(hit["verdict"] == "continuation" for hit in result["retrieved"])
        )
        wrong_page = sum(1 for result in results if not result["derivation_correct"])
        print(
            f"\nsummary over {len(results)} audited page-miss item(s): {wrong_page} with a wrongly "
            f"derived page, {continuation} a continuation page, "
            f"{len(results) - continuation - wrong_page} neither"
        )
        print(
            f"continuation-aware page hits for this run: {exact_total} exact + {continuation} "
            f"continuation = {exact_total + continuation} of {len(hits_by_item)} items"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
