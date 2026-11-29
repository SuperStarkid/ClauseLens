"""Offline gold-set integrity check against the manifest hash (D8).

The gold set is frozen: `datasets/gold-extractive.jsonl` must byte-for-byte match the
sha256 recorded in `datasets/manifest.json`, and its row count must match too. This module
exposes that check as a reusable function and a CLI so it can be run by hand, in CI, or as a
pre-commit guard without importing the eval runner or touching the database.

Usage:
    uv run python -m services.eval.check_gold
    uv run python -m services.eval.check_gold --json
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
MANIFEST_PATH = REPO / "datasets" / "manifest.json"
GOLD_PATH = REPO / "datasets" / "gold-extractive.jsonl"

REQUIRED_ITEM_FIELDS = (
    "item_id",
    "clause",
    "question",
    "doc_id",
    "expected_page",
    "expected_text",
)


def check() -> dict[str, Any]:
    """Return a result dict; raise SystemExit with a message on any failure."""
    if not MANIFEST_PATH.is_file():
        raise SystemExit(f"missing manifest: {MANIFEST_PATH}")
    if not GOLD_PATH.is_file():
        raise SystemExit(f"missing gold set: {GOLD_PATH}")

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    gold_entry = manifest.get("gold") or {}
    expected_hash = gold_entry.get("sha256")
    expected_count = gold_entry.get("count")
    if not expected_hash:
        raise SystemExit("manifest has no gold.sha256; build it: make gold")

    actual_hash = hashlib.sha256(GOLD_PATH.read_bytes()).hexdigest()
    if actual_hash != expected_hash:
        raise SystemExit(
            "gold set drifted from manifest: "
            f"manifest {expected_hash[:12]}... vs file {actual_hash[:12]}... "
            "(D8: do not edit datasets/gold-extractive.jsonl after the first measured run)"
        )

    lines = [line for line in GOLD_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    items = [json.loads(line) for line in lines]
    if expected_count is not None and len(items) != expected_count:
        raise SystemExit(
            f"gold row count mismatch: manifest says {expected_count}, file has {len(items)}"
        )

    doc_ids = {doc["doc_id"] for doc in manifest.get("documents", [])}
    for item in items:
        missing = [field for field in REQUIRED_ITEM_FIELDS if field not in item]
        if missing:
            raise SystemExit(f"{item.get('item_id', '?')}: missing fields {missing}")
        if doc_ids and item["doc_id"] not in doc_ids:
            raise SystemExit(f"{item['item_id']}: doc_id not in manifest documents")
        if not isinstance(item["expected_page"], int) or item["expected_page"] < 1:
            raise SystemExit(f"{item['item_id']}: invalid expected_page")
        if not item["expected_text"].strip():
            raise SystemExit(f"{item['item_id']}: empty expected_text")

    return {
        "ok": True,
        "path": str(GOLD_PATH.relative_to(REPO)),
        "sha256": actual_hash,
        "count": len(items),
        "manifest_count": expected_count,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)

    result = check()
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"gold set OK: {result['count']} items, sha256 {result['sha256'][:12]}...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

