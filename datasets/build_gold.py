"""Step 4a: derive the frozen gold set from CUAD's span annotations.

CUAD's master CSV only carries short answers ("Delaware", "Yes"), which cannot be
located on a page. The SQuAD-style `CUAD_v1.json` carries the annotated *spans*
(`answer_start` + full clause text) instead, so this script uses that file.

CUAD gives no page numbers (D7), so `expected_page` is derived here: normalise the
answer span, then find the pages of *our* doc whose pdfplumber text contains a prefix
of it. A prefix is used rather than the whole span because a clause may be split by a
page break or wrapped differently by the two extractors. An item is kept only when a
prefix matches **exactly one** page; ambiguous and unlocated items are counted in the
report and in `datasets/manifest.json`, never silently dropped.

Selection (D8): the gold set is frozen at build time, limited to a small set of clause types, and
hashed in the manifest. The eval runner refuses to run if the file's hash changed, so
a "tuned" gold set cannot be measured by accident.

Usage:
    uv run python -m datasets.build_gold            # build + write manifest entry
    uv run python -m datasets.build_gold --report   # print counts, write nothing

The annotations file is cached at data/raw/cuad_v1.json (gitignored, ~40 MB) and
downloaded once on first use.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from packages.core.text import normalise
from services.ingest.extract import read_pages

REPO = Path(__file__).resolve().parents[1]
RAW_DIR = REPO / "data" / "raw"
ANNOTATIONS = RAW_DIR / "cuad_v1.json"
MANIFEST_PATH = REPO / "datasets" / "manifest.json"
GOLD_PATH = REPO / "datasets" / "gold-extractive.jsonl"

HF_ANNOTATIONS = (
    "https://huggingface.co/datasets/theatticusproject/cuad/resolve/main/CUAD_v1/CUAD_v1.json"
)
USER_AGENT = "clauselens-research/0.1 (educational portfolio project)"

# One entry per measured clause type: CUAD question id suffix -> (question we ask, short id)
CLAUSES: dict[str, dict[str, str]] = {
    "Governing Law": {
        "clause": "governing_law",
        "question": "What law governs this agreement?",
    },
    "Termination For Convenience": {
        "clause": "termination_for_convenience",
        "question": "Can either party terminate this agreement for convenience?",
    },
    "Cap On Liability": {
        "clause": "cap_on_liability",
        "question": "Is either party's liability capped, and if so to what amount?",
    },
    "Change Of Control": {
        "clause": "change_of_control",
        "question": "What happens to this agreement on a change of control?",
    },
    "Ip Ownership Assignment": {
        "clause": "ip_ownership_assignment",
        "question": "Who owns the intellectual property created under this agreement?",
    },
    "Non-Compete": {
        "clause": "non_compete",
        "question": "Is there a non-compete obligation, and what are its terms?",
    },
}
TARGET_ITEMS = 30
# Prefix lengths tried, longest first: a long prefix is specific, a short one survives
# extraction differences (hyphenation, line breaks, Unicode) but matches more pages.
PREFIX_LENGTHS = (240, 160, 120, 90, 60)
MIN_NEEDLE_CHARS = 40


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _ensure_annotations() -> Path:
    """Download CUAD_v1.json once into data/raw/."""
    if ANNOTATIONS.exists() and ANNOTATIONS.stat().st_size > 1_000_000:
        return ANNOTATIONS
    print(f"downloading {HF_ANNOTATIONS} (~40 MB) ...")
    request = urllib.request.Request(HF_ANNOTATIONS, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=600) as response:
        body = response.read()
    if not body.lstrip().startswith(b"{"):
        raise SystemExit(f"unexpected response (first bytes {body[:40]!r})")
    ANNOTATIONS.parent.mkdir(parents=True, exist_ok=True)
    ANNOTATIONS.write_bytes(body)
    return ANNOTATIONS


def _annotations_by_title() -> dict[str, Any]:
    """CUAD contract title (no '.pdf') -> its single paragraph with all 41 qas."""
    data = json.loads(_ensure_annotations().read_text(encoding="utf-8"))
    by_title: dict[str, Any] = {}
    for contract in data["data"]:
        paragraphs = contract.get("paragraphs") or []
        if paragraphs:
            by_title[contract["title"]] = paragraphs[0]
    return by_title


def _page_texts(doc: dict[str, Any]) -> list[str]:
    """Normalised text per page, index 0 = page 1."""
    pages = read_pages(RAW_DIR / doc["file"])
    return [normalise(page.text) for page in pages]


def _locate(answer_text: str, page_norms: list[str]) -> tuple[int | None, str]:
    """Page whose text contains a uniquely-matching prefix of `answer_text`.

    Returns (page, locator) or (None, reason). Reasons are counted in the report so a
    drop in located items is visible rather than looking like a smaller dataset.
    """
    needle_full = normalise(answer_text)
    if len(needle_full) < MIN_NEEDLE_CHARS:
        return None, "answer_too_short"
    for length in PREFIX_LENGTHS:
        needle = needle_full[:length]
        if len(needle) < MIN_NEEDLE_CHARS:
            continue
        hits = [index + 1 for index, text in enumerate(page_norms) if needle in text]
        if len(hits) == 1:
            return hits[0], f"prefix_{min(length, len(needle_full))} chars"
        if len(hits) > 1:
            return None, f"ambiguous_{len(hits)}_pages"
    return None, "not_in_extracted_text"


def _candidates(
    doc: dict[str, Any], paragraph: Any, page_norms: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Located annotation spans and unlocated spans for one document.

    One pass produces both, so the located/unlocated counts in the report always
    describe the same evaluation of `_locate` (D7).
    """
    found: list[dict[str, Any]] = []
    missed: list[dict[str, str]] = []
    for column, spec in CLAUSES.items():
        qa = next(
            (q for q in paragraph["qas"] if q["id"].endswith(f"__{column}")),
            None,
        )
        if not qa or not qa.get("answers"):
            continue
        seen_pages: set[int] = set()
        for answer in qa["answers"]:
            page, locator = _locate(answer["text"], page_norms)
            if page is None:
                missed.append(
                    {
                        "doc_id": doc["doc_id"],
                        "clause": spec["clause"],
                        "reason": locator,
                        "answer_preview": " ".join(answer["text"].split())[:80],
                    }
                )
                continue
            if page in seen_pages:  # two annotations on the same page are one citation
                continue
            seen_pages.add(page)
            found.append(
                {
                    "clause": spec["clause"],
                    "question": spec["question"],
                    "doc_id": doc["doc_id"],
                    "expected_page": page,
                    "expected_text": " ".join(answer["text"].split()),
                    "answer_start": answer["answer_start"],
                    "cuad_question_id": qa["id"],
                    "page_locator": locator,
                }
            )
    return found, missed


def build(limit: int = TARGET_ITEMS) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Locate candidates for all 50 documents, then freeze `limit` of them."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    paragraphs = _annotations_by_title()

    per_clause: dict[str, list[dict[str, Any]]] = {spec["clause"]: [] for spec in CLAUSES.values()}
    counters: dict[str, int] = {
        "documents": 0,
        "documents_without_annotations": 0,
        "spans_unlocated": 0,
    }
    reasons: dict[str, int] = {}
    unlocated: list[dict[str, str]] = []

    for doc in manifest["documents"]:
        title = doc["original_name"][:-4] if doc["original_name"].lower().endswith(".pdf") else doc["original_name"]
        paragraph = paragraphs.get(title)
        if paragraph is None:
            counters["documents_without_annotations"] += 1
            continue
        counters["documents"] += 1
        found, missed = _candidates(doc, paragraph, _page_texts(doc))
        counters["spans_unlocated"] += len(missed)
        for entry in missed:
            reasons[entry["reason"]] = reasons.get(entry["reason"], 0) + 1
        unlocated.extend(missed)
        for candidate in found:
            per_clause[candidate["clause"]].append(candidate)

    # Round-robin so every clause type appears, falling back to whichever pool still has
    # items. Derived from CLAUSES so the two cannot drift. Documents stay in manifest order,
    # which is the corpus selection order.
    order = [spec["clause"] for spec in CLAUSES.values()]
    queues = {clause: list(items) for clause, items in per_clause.items()}
    selected: list[dict[str, Any]] = []
    while len(selected) < limit and any(queues.values()):
        for clause in order:
            if len(selected) >= limit:
                break
            if queues.get(clause):
                selected.append(queues[clause].pop(0))

    for index, item in enumerate(selected, start=1):
        item["item_id"] = f"g{index:03d}"
        item["dataset"] = "CUAD v1"
    fields = [
        "item_id",
        "clause",
        "question",
        "doc_id",
        "expected_page",
        "expected_text",
        "answer_start",
        "cuad_question_id",
        "page_locator",
        "dataset",
    ]
    selected = [{field: item[field] for field in fields} for item in selected]

    report = {
        **counters,
        "candidates_per_clause": {clause: len(items) for clause, items in per_clause.items()},
        "unlocated_reasons": reasons,
        "selected": len(selected),
        "selected_per_clause": {
            clause: sum(1 for item in selected if item["clause"] == clause) for clause in order
        },
        "unlocated_items": unlocated,
    }
    return selected, report


def write(selected: list[dict[str, Any]], report: dict[str, Any]) -> dict[str, Any]:
    """Write the JSONL gold set and record its hash/counts in datasets/manifest.json."""
    body = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in selected)
    # Bytes, not write_text: on Windows write_text turns every "\n" into "\r\n",
    # which changes the file hash the eval runner checks against the manifest.
    GOLD_PATH.write_bytes(body.encode("utf-8"))

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest["gold"] = {
        "path": "datasets/gold-extractive.jsonl",
        "count": len(selected),
        "sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "built_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "clauses": sorted({item["clause"] for item in selected}),
        "selection_rule": (
            f"round-robin over the {len(CLAUSES)} measured clause types in datasets/manifest.json document "
            "order, first N located annotation spans; an item is located only when a normalised "
            "prefix of the CUAD answer span occurs on exactly one page of that document"
        ),
        "candidates_per_clause": report["candidates_per_clause"],
        "selected_per_clause": report["selected_per_clause"],
        "spans_unlocated": report["spans_unlocated"],
        "unlocated_reasons": report["unlocated_reasons"],
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest["gold"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, default=TARGET_ITEMS, help="gold items to freeze")
    parser.add_argument("--report", action="store_true", help="print counts only, write nothing")
    args = parser.parse_args(argv)

    selected, report = build(limit=args.limit)
    print(json.dumps({k: v for k, v in report.items() if k != "unlocated_items"}, indent=2))
    if report["unlocated_items"]:
        print(f"{len(report['unlocated_items'])} unlocated span(s), first 5:")
        for item in report["unlocated_items"][:5]:
            print(f"  {item['doc_id'][:40]:40s} {item['clause']:28s} {item['reason']}")

    if args.report:
        print("\n--report: nothing written")
        return 0

    gold = write(selected, report)
    print(f"\nwrote {GOLD_PATH.relative_to(REPO)}: {gold['count']} items, sha256={gold['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
