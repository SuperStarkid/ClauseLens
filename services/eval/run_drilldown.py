"""Per-contract drill-down eval (D23): page recall at a stated slot budget of N candidates x c chunks.

Stage one ranks contracts (D21). This runner then drills `c` chunks from **each** of the top `N`
contracts, lays them out round-robin in stage-one order, and asks whether the gold page is in the
pool for a budget of `B = N x c` slots. The equal-budget baseline runs in the same pass: one
unscoped hybrid query per item, truncated to the same `B`, so the drill pool is only ever compared
against retrieval that was allowed to spend the same number of slots.

The metric definition, the pre-registered configuration (N=20, c in {1,2,3}) and the adoption rule
were fixed in D23 before this file was run. Nothing here is tuned after the fact; `--candidate-docs`
and `--per-contract` exist so a wider sweep can be reported as exploratory, which is not the same
as the headline.

Usage:
    uv run python -m services.eval.run_drilldown                        # N=20, c=1..3, all gold items
    uv run python -m services.eval.run_drilldown --candidate-docs 10 --per-contract 3 --tag drill10x3
    uv run python -m services.eval.run_drilldown --dry-run              # print, write nothing
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from typing import Any

from packages.core import db, settings
from packages.core.retrieve import (
    DEFAULT_CANDIDATE_DOCS,
    DEFAULT_CHUNK_TABLE,
    drill_candidates,
    identify_contracts,
    retrieve,
)
from services.eval.compare_runs import _bootstrap_diff, _mcnemar
from services.eval.metrics import (
    METRIC_DEFINITIONS,
    page_rank,
    run_wilson_intervals,
)
from services.eval.run_eval import ITEM_FIELDS, MANIFEST_PATH, REPO, RUNS_DIR, load_gold

# Pre-registered in D23: N=20 contracts, up to 3 chunks per contract (budgets 20/40/60 slots).
PER_CONTRACT = 3


def _drill(
    question: str,
    conn: Any,
    candidates: list[str],
    per_contract: int,
    retriever: str,
    table: str = DEFAULT_CHUNK_TABLE,
) -> list[dict[str, Any]]:
    """Round-robin slot list: the r-th best chunk of each candidate, r = 1..c outer, rank inner.

    `drill_candidates` returns the same per-contract lists `retrieve(doc_id=...)` would, in two
    window queries; `verify_against_retrieve` checks that equality against the per-contract path.
    """
    drilled = drill_candidates(question, conn, candidates, per_contract, retriever, table=table)
    per_contract_hits: list[list[dict[str, Any]]] = [drilled.get(doc, []) for doc in candidates]
    slots: list[dict[str, Any]] = []
    for depth in range(per_contract):
        for rank, hits in enumerate(per_contract_hits, start=1):
            if depth < len(hits):
                hit = hits[depth]
                slots.append(
                    {
                        "contract_rank": rank,
                        "within_rank": depth + 1,
                        "chunk_id": hit["chunk_id"],
                        "doc_id": hit["doc_id"],
                        "page": hit["page"],
                    }
                )
    return slots


def _prefix(slots: list[dict[str, Any]], per_contract: int) -> list[dict[str, Any]]:
    """The first N x per_contract slots of the round-robin list (keeps the same order)."""
    return [slot for slot in slots if slot["within_rank"] <= per_contract]


def _first_page_slot(slots: list[dict[str, Any]], doc_id: str, page: int) -> int | None:
    """1-based slot index of the first slot citing exactly this page, or None."""
    return page_rank(slots, doc_id, page)


def verify_against_retrieve(
    items: list[dict[str, Any]],
    candidate_docs: int,
    per_contract: int,
    retriever: str = "hybrid",
    sample: int = 2,
    table: str = DEFAULT_CHUNK_TABLE,
) -> dict[str, Any]:
    """Check the two-window-query shortcut returns exactly the per-contract rows (D23).

    `drill_candidates` is an implementation shortcut for `retrieve(doc_id=<contract>)`; if it
    changed the rows the metric would be measuring a different retriever. Every candidate of the
    first `sample` gold items is compared chunk-for-chunk, so a mismatch is a published failure,
    not something discovered later.
    """
    conn = db.connect()
    checked = 0
    mismatches: list[dict[str, Any]] = []
    try:
        for item in items[:sample]:
            question = item["question"]
            candidates = identify_contracts(
                question, conn=conn, limit=candidate_docs, table=table
            )
            fast = drill_candidates(
                question, conn, candidates, per_contract, retriever, table=table
            )
            for doc_id in candidates:
                slow = retrieve(
                    question,
                    k=per_contract,
                    conn=conn,
                    retriever=retriever,
                    doc_id=doc_id,
                    table=table,
                )
                fast_rows = [(hit["chunk_id"], hit["page"]) for hit in fast.get(doc_id, [])]
                slow_rows = [(hit["chunk_id"], hit["page"]) for hit in slow]
                checked += 1
                if fast_rows != slow_rows:
                    mismatches.append(
                        {"doc_id": doc_id, "window_query": fast_rows, "per_contract": slow_rows}
                    )
    finally:
        conn.close()
    return {"contracts_checked": checked, "mismatches": mismatches}


def evaluate(
    items: list[dict[str, Any]],
    candidate_docs: int,
    per_contract: int,
    retriever: str = "hybrid",
    table: str = DEFAULT_CHUNK_TABLE,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Drill every item once at c = per_contract, then slice prefixes for every smaller c."""
    rows: list[dict[str, Any]] = []
    depths = list(range(1, per_contract + 1))
    max_budget = candidate_docs * per_contract
    conn = db.connect()
    # Two stage-one queries + two chunk queries + one baseline. The per-contract path this metric
    # is defined on would be 2 + N + 1; `drill_candidates` returns the same rows either way.
    queries_per_item = 5
    try:
        for item in items:
            started = time.perf_counter()
            question = item["question"]
            candidates = identify_contracts(
                question, conn=conn, limit=candidate_docs, table=table
            )
            stage1_rank = next(
                (rank for rank, doc in enumerate(candidates, start=1) if doc == item["doc_id"]),
                None,
            )
            drill_started = time.perf_counter()
            slots = _drill(question, conn, candidates, per_contract, retriever, table=table)
            drill_ms = round((time.perf_counter() - drill_started) * 1000)
            # Equal-budget baseline: one unscoped query, truncated per budget below. Same items,
            # same question -- the only difference is how the slots are allocated.
            unscoped = retrieve(
                question, k=max_budget, conn=conn, retriever=retriever, table=table
            )
            row: dict[str, Any] = {
                **{field: item[field] for field in ITEM_FIELDS},
                "question_asked": question,
                "stage1_rank": stage1_rank,
                "candidates": len(candidates),
                "unscoped_page_rank": page_rank(unscoped, item["doc_id"], item["expected_page"]),
                "drill_ms": drill_ms,
                "item_ms": round((time.perf_counter() - started) * 1000),
                "slots": slots,
            }
            for depth in depths:
                pool = _prefix(slots, depth)
                row[f"slots_{depth}"] = len(pool)
                row[f"distinct_pages_{depth}"] = len(
                    {(slot["doc_id"], slot["page"]) for slot in pool}
                )
                row[f"drill_page_rank_{depth}"] = _first_page_slot(
                    pool, item["doc_id"], item["expected_page"]
                )
            rows.append(row)
    finally:
        conn.close()
    return rows, {"queries_per_item": queries_per_item}


def summarise(
    rows: list[dict[str, Any]], candidate_docs: int, per_contract: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Rates, their Wilson intervals and the paired comparisons against the equal budget."""
    n = len(rows)
    if not n:
        raise ValueError("no items to score")
    identified = [row for row in rows if row["stage1_rank"] is not None]
    metrics: dict[str, Any] = {
        "items": n,
        "candidate_docs": candidate_docs,
        "per_contract_max": per_contract,
        "drill_identified": len(identified),
        f"drill_contract_recall@{candidate_docs}": round(len(identified) / n, 4),
    }
    comparisons: dict[str, Any] = {}
    for depth in range(1, per_contract + 1):
        budget = candidate_docs * depth
        key = f"{candidate_docs}x{depth}"
        drill_hit = [1 if row[f"drill_page_rank_{depth}"] is not None else 0 for row in rows]
        base_hit = [
            1
            if row["unscoped_page_rank"] is not None and row["unscoped_page_rank"] <= budget
            else 0
            for row in rows
        ]
        buried = [row for row in identified if row[f"drill_page_rank_{depth}"] is not None]
        metrics[f"drill_page_recall@{key}"] = round(sum(drill_hit) / n, 4)
        metrics[f"drill_clause_recall_given_contract@{key}"] = (
            round(len(buried) / len(identified), 4) if identified else None
        )
        metrics[f"drill_slots_used@{key}"] = round(
            sum(row[f"slots_{depth}"] for row in rows) / n, 2
        )
        metrics[f"drill_distinct_pages@{key}"] = round(
            sum(row[f"distinct_pages_{depth}"] for row in rows) / n, 2
        )
        metrics[f"unscoped_page_recall@{budget}"] = round(sum(base_hit) / n, 4)
        # Identity check from D23: page recall = contract recall x clause recall given contract.
        product = metrics[f"drill_clause_recall_given_contract@{key}"]
        expected = metrics[f"drill_contract_recall@{candidate_docs}"] * (product or 0.0)
        metrics[f"drill_identity_delta@{key}"] = round(
            abs(metrics[f"drill_page_recall@{key}"] - expected), 6
        )

        discordant_drill = sum(1 for d, b in zip(drill_hit, base_hit) if d == 1 and b == 0)
        discordant_base = sum(1 for d, b in zip(drill_hit, base_hit) if d == 0 and b == 1)
        diff, lo, hi = _bootstrap_diff(drill_hit, base_hit)
        comparisons[key] = {
            "slot_budget": budget,
            "drill_hits": sum(drill_hit),
            "unscoped_hits": sum(base_hit),
            "diff": round(diff, 4),
            "bootstrap95": [round(lo, 4), round(hi, 4)],
            "mcnemar_b": discordant_drill,
            "mcnemar_c": discordant_base,
            "mcnemar_p": round(_mcnemar(discordant_drill, discordant_base), 4),
        }
    for depth in range(1, per_contract + 1):
        key = f"{candidate_docs}x{depth}"
        if metrics[f"drill_identity_delta@{key}"] >= 1e-3:
            raise ValueError(
                f"D23 decomposition identity failed at {key}: drill_page_recall "
                f"{metrics[f'drill_page_recall@{key}']} != contract_recall x clause_recall"
            )
    return metrics, comparisons


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--candidate-docs",
        type=int,
        default=DEFAULT_CANDIDATE_DOCS,
        metavar="N",
        help=f"contracts identified by stage one and drilled (default {DEFAULT_CANDIDATE_DOCS}, D23)",
    )
    parser.add_argument(
        "--per-contract",
        type=int,
        default=PER_CONTRACT,
        metavar="C",
        help=f"chunks drilled from each candidate contract (default {PER_CONTRACT})",
    )
    parser.add_argument("--limit", type=int, default=0, help="score only the first N gold items")
    parser.add_argument(
        "--retriever", choices=("dense", "lexical", "hybrid"), default="hybrid"
    )
    parser.add_argument(
        "--chunk-table",
        default=DEFAULT_CHUNK_TABLE,
        choices=("chunks", "chunks_clause"),
        help="chunk corpus the drill runs on (default chunks_clause, D27; D23's numbers used chunks)",
    )
    parser.add_argument("--tag", default=None, help="label in the run filename")
    parser.add_argument("--dry-run", action="store_true", help="print metrics, write no run file")
    args = parser.parse_args(argv)

    if args.candidate_docs <= 0 or args.per_contract <= 0:
        raise SystemExit("--candidate-docs and --per-contract must be positive")

    items = load_gold(args.limit)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    tag = args.tag or f"drill{args.candidate_docs}x{args.per_contract}"
    started = time.perf_counter()
    print("verifying drill_candidates against per-contract retrieve()...")
    equivalence = verify_against_retrieve(
        items, args.candidate_docs, args.per_contract, args.retriever, table=args.chunk_table
    )
    print(
        f"  {equivalence['contracts_checked']} contracts checked, "
        f"{len(equivalence['mismatches'])} mismatch(es)"
    )
    if equivalence["mismatches"]:
        print(
            "  WARNING: the window-query shortcut disagrees with the per-contract path; "
            "the numbers below are NOT the D23 metric. See equivalence_check in the run file."
        )
    rows, plan = evaluate(
        items, args.candidate_docs, args.per_contract, args.retriever, table=args.chunk_table
    )
    seconds = time.perf_counter() - started
    metrics, comparisons = summarise(rows, args.candidate_docs, args.per_contract)

    run = {
        "tag": tag,
        "mode": "drilldown",
        "context": (
            "per-contract drill pool: c chunks from each of N identified contracts, round-robin "
            "in stage-one order (D23); baseline is one unscoped query truncated to the same budget"
        ),
        "ran_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "embed_model": settings.embed_model(),
        "retriever": args.retriever,
        "chunk_table": args.chunk_table,
        "candidate_docs": args.candidate_docs,
        "per_contract": args.per_contract,
        "slot_budgets": [args.candidate_docs * depth for depth in range(1, args.per_contract + 1)],
        "retrieval": (
            "hybrid (bge cosine + Postgres full-text, RRF k=60) per contract; stage one is "
            "identify_contracts (document-mean dense + document-lexical, RRF), D21/D23"
        ),
        "cost": {
            "queries_per_item": plan["queries_per_item"],
            "note": "stage one + one drill query per candidate + one equal-budget unscoped baseline",
        },
        "generation": {"enabled": False, "model": None, "prompt_version": None},
        "gold": {
            "path": manifest["gold"]["path"],
            "count": len(items),
            "sha256": manifest["gold"]["sha256"],
            "built_at_utc": manifest["gold"].get("built_at_utc"),
        },
        "metric_definitions": METRIC_DEFINITIONS,
        "equivalence_check": equivalence,
        "metrics": metrics,
        "comparisons": comparisons,
        "wilson_intervals": run_wilson_intervals(
            {k: v for k, v in metrics.items() if isinstance(v, (int, float)) and not isinstance(v, bool)},
            len(rows),
        ),
        "wall_seconds": round(seconds, 1),
        "unmeasured": [
            "answer generation (this runner measures retrieval layout only)",
            "latency under load (single-process, warm embedder)",
        ],
        "items": rows,
    }

    print(
        f"drill-down | gold items: {len(items)} | N={args.candidate_docs} contracts "
        f"| c=1..{args.per_contract} | {settings.embed_model()}"
    )
    print(
        f"  contract recall@{args.candidate_docs}: "
        f"{metrics['drill_identified']}/{len(rows)} "
        f"({metrics[f'drill_contract_recall@{args.candidate_docs}']:.4f})  <- ceiling"
    )
    print(f"  {'budget':>7}  {'drill':>12}  {'unscoped':>12}  {'diff':>8}  {'bootstrap 95%':>22}  {'McNemar':>18}")
    for key, comp in comparisons.items():
        budget = comp["slot_budget"]
        drill_ci = run["wilson_intervals"].get(f"drill_page_recall@{key}", [0.0, 0.0])
        base_ci = run["wilson_intervals"].get(f"unscoped_page_recall@{budget}", [0.0, 0.0])
        print(
            f"  {budget:>7}  "
            f"{comp['drill_hits']:>3}/{len(rows)} [{drill_ci[0]:.3f},{drill_ci[1]:.3f}]  "
            f"{comp['unscoped_hits']:>3}/{len(rows)} [{base_ci[0]:.3f},{base_ci[1]:.3f}]  "
            f"{comp['diff']:>+8.4f}  "
            f"[{comp['bootstrap95'][0]:+.4f},{comp['bootstrap95'][1]:+.4f}]  "
            f"b={comp['mcnemar_b']} c={comp['mcnemar_c']} p={comp['mcnemar_p']:.4f}"
        )
    print(
        f"  query cost: {plan['queries_per_item']} per question (2 stage-one + 2 drill window "
        f"queries + 1 baseline); the per-contract path this metric is defined on would be "
        f"{args.candidate_docs + 3}. Wall {run['wall_seconds']}s for {len(rows)} items."
    )

    if args.dry_run:
        print("\n--dry-run: no run file written")
        return 0

    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = RUNS_DIR / f"{stamp}-{tag}.json"
    path.write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {path.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
