"""Re-derive the retrieval numbers -- and their split -- from a committed run file.

`recall@k` answers two questions at once: did retrieval pick the right **contract**, and did it
then find the right **page** in it? The gold questions name no contract ("What law governs this
agreement?" is asked 15 times against 15 different documents), so the page can only be right
when the contract was right first. The two rates are not the same failure and do not have the
same fix, so this prints them separately, plus the decomposition

    recall@k = doc_recall@k (contract hit) x clause_recall_given_contract@k

which says which half is costing you. It reads the run file only -- no database, no API, no
quota -- so adding a metric never means re-running retrieval or touching the frozen gold set.

Usage:
    uv run python -m services.eval.report docs/runs/20261128T192629Z-full.json
    uv run python -m services.eval.report docs/runs/*.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from services.eval.metrics import (
    DEFAULT_KS,
    page_or_adjacent,
    summarise,
    wilson_interval,
)


def split_at(rows: list[dict[str, Any]], k: int) -> dict[str, Any]:
    """Contract hit, clause-page recall and the conditional rate, for one k."""
    identified = [
        row for row in rows if row.get("doc_rank") is not None and row["doc_rank"] <= k
    ]
    on_page = [
        row
        for row in identified
        if row.get("page_rank") is not None and row["page_rank"] <= k
    ]
    return {
        "identified": len(identified),
        "page_hits": len(on_page),
        "items": len(rows),
        "given_contract": len(on_page) / len(identified) if identified else None,
    }


def by_clause(rows: list[dict[str, Any]], k: int) -> dict[str, dict[str, Any]]:
    """The same split per clause type: one weak clause can hide behind a strong one."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(row.get("clause", "unknown"), []).append(row)
    return {clause: split_at(group, k) for clause, group in sorted(groups.items())}


def page_misses(rows: list[dict[str, Any]], k: int) -> list[dict[str, Any]]:
    """Items whose contract was found but whose page was not, with the pages it did return.

    These are the D7 suspects: an expected page derived from the CUAD span can be one page off,
    and a miss that returns the neighbour page is a page-derivation bug, not a retrieval one.
    """
    misses = []
    for row in rows:
        if row.get("doc_rank") is None or row["doc_rank"] > k:
            continue
        if row.get("page_rank") is not None and row["page_rank"] <= k:
            continue
        pages = sorted(
            {
                hit["page"]
                for hit in row.get("hits", [])
                if hit["doc_id"] == row["doc_id"]
            }
        )
        misses.append(
            {
                "item_id": row["item_id"],
                "clause": row.get("clause"),
                "expected_page": row["expected_page"],
                "doc_rank": row["doc_rank"],
                "pages_returned": pages,
            }
        )
    return misses


def _rate(hits: int, total: int) -> str:
    return f"{hits}/{total} ({hits / total:.4f})" if total else f"{hits}/0 (n/a)"


def report(path: Path, ks: tuple[int, ...] = DEFAULT_KS) -> int:
    run = json.loads(path.read_text(encoding="utf-8"))
    rows = run.get("items") or []
    label = f"{path.name}  tag={run.get('tag')}  {len(rows)} items  k={run.get('k')}"
    print(f"== {label}")

    if not rows:
        print("   the run file has no items: nothing to split")
        return 0
    if run.get("mode") == "oracle":
        print(
            "   oracle mode: retrieval is bypassed by construction, ranks are meaningless"
        )
        return 0

    print()
    print(
        "   k  contract hit@k      clause page@k       page|adjacent@k     | given contract"
    )
    for k in ks:
        s = split_at(rows, k)
        given = "n/a" if s["given_contract"] is None else f"{s['given_contract']:.4f}"
        adjacent = sum(1 for row in rows if page_or_adjacent(row, k))
        print(
            f"  {k:2d}  {_rate(s['identified'], s['items']):<18}"
            f"  {_rate(s['page_hits'], s['items']):<18}"
            f"  {_rate(adjacent, len(rows)):<18} | {given}"
        )

    print()
    for k in ks:
        s = split_at(rows, k)
        ci_c = wilson_interval(s["identified"], s["items"])
        ci_p = wilson_interval(s["page_hits"], s["items"])
        print(
            f"   @{k}: contract hit CI95%=[{ci_c[0]:.4f},{ci_c[1]:.4f}]  "
            f"clause page CI95%=[{ci_p[0]:.4f},{ci_p[1]:.4f}]"
        )

    top = max(ks)
    s = split_at(rows, top)
    if s["given_contract"] is not None:
        print(
            f"\n   decomposition @{top}: contract hit {s['identified']}/{s['items']}"
            f" x clause page {s['page_hits']}/{s['identified']} = recall {s['page_hits']}/{s['items']}"
        )

    print(f"\n   by clause @{top}:")
    for clause, group in by_clause(rows, top).items():
        given = (
            "n/a"
            if group["given_contract"] is None
            else f"{group['given_contract']:.4f}"
        )
        print(
            f"     {clause:<22} contract {_rate(group['identified'], group['items']):<18}"
            f" page {_rate(group['page_hits'], group['items']):<18} given {given}"
        )

    misses = page_misses(rows, top)
    if misses:
        print(f"\n   contract found, page missed ({len(misses)}):")
        for miss in misses:
            pages = ", ".join(str(page) for page in miss["pages_returned"]) or "none"
            print(
                f"     {miss['item_id']:<6} {miss['clause']!s:<18}"
                f" expected p{miss['expected_page']:<3} returned p{pages}"
                f"  (doc rank {miss['doc_rank']})"
            )

    summary = summarise(rows, ks)
    print(
        f"\n   summarise() cross-check: doc_recall@{top}={summary[f'doc_recall@{top}']},"
        f" recall@{top}={summary[f'recall@{top}']}"
    )
    print()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+", metavar="RUN", help="committed run file(s)")
    parser.add_argument(
        "--ks", type=int, nargs="+", default=list(DEFAULT_KS), help="cutoffs to report"
    )
    args = parser.parse_args(argv)
    for path in args.runs:
        report(Path(path), tuple(args.ks))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
