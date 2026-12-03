"""Stage-one contract ranking: where the gold contract lands in each signal (D37).

Stage one (`identify_contracts`, D21) fuses two document-level signals by reciprocal rank
fusion: the mean cosine of a contract's best chunks, and ts_rank over its whole text. With 50
contracts and a pool of 50, both signals score every contract, so stage one is a pure ranking
question and can be audited without running stage two or any retrieval at all.

This tool records, per gold item, the contract's rank in each signal and under several fusion
variants, then reports how many items each variant puts inside a cutoff. A variant that wins here
only changes which contracts stage two may search; it is a stage-one result, not an end-to-end one,
so a winner still has to be measured through `run_eval --candidate-docs`.

Usage:
    uv run python -m services.eval.diagnose_stage1
    uv run python -m services.eval.diagnose_stage1 --table chunks_clause --json docs/runs/<stamp>-stage1.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.core import db
from packages.core.retrieve import DOC_CHUNKS, DOC_POOL, RRF_K, embed_query

REPO = Path(__file__).resolve().parents[2]
GOLD_PATH = REPO / "datasets" / "gold-extractive.jsonl"
CUTOFFS = (5, 10, 20, 30, 40)

# Weights on the two signals' reciprocal-rank contributions. RRF by rank, not by score: the two
# signals are not on a comparable scale (cosine mean vs ts_rank), which is why D21 fused ranks.
VARIANTS: dict[str, dict[str, float]] = {
    "rrf 1:1 (adopted, D21)": {"dense": 1.0, "lexical": 1.0},
    "dense only": {"dense": 1.0, "lexical": 0.0},
    "lexical only": {"dense": 0.0, "lexical": 1.0},
    "rrf 2:1 dense": {"dense": 2.0, "lexical": 1.0},
    "rrf 3:1 dense": {"dense": 3.0, "lexical": 1.0},
    "rrf 1:2 dense": {"dense": 1.0, "lexical": 2.0},
}


def weighted_rrf(
    rankings: dict[str, Sequence[str]], weights: dict[str, float], limit: int
) -> list[str]:
    """Fuse named rankings by weighted reciprocal rank, best first, at most `limit` keys.

    A signal with weight 0 is skipped, so this also expresses the single-signal variants.
    """
    scores: dict[str, float] = {}
    for name, ranking in rankings.items():
        weight = weights.get(name, 0.0)
        if not weight:
            continue
        for rank, doc in enumerate(ranking, start=1):
            scores[doc] = scores.get(doc, 0.0) + weight / (RRF_K + rank)
    return sorted(scores, key=lambda doc: scores[doc], reverse=True)[:limit]


def rank_of(ranking: Sequence[str], doc: str) -> int | None:
    """1-based position of `doc` in `ranking`, or None when it does not appear."""
    for rank, candidate in enumerate(ranking, start=1):
        if candidate == doc:
            return rank
    return None


def summarise(items: Sequence[dict[str, Any]], variants: Sequence[str]) -> dict[str, Any]:
    """Per-variant hit counts at every cutoff, plus the per-signal and best-signal counts."""
    out: dict[str, Any] = {
        "items": len(items),
        "cutoffs": list(CUTOFFS),
        "variants": {
            name: {
                f"hit@{cutoff}": sum(
                    1 for item in items if item["ranks"][name] is not None and item["ranks"][name] <= cutoff
                )
                for cutoff in CUTOFFS
            }
            for name in variants
        },
        "best_signal": {
            f"hit@{cutoff}": sum(
                1
                for item in items
                if any(
                    item["ranks"][signal] is not None and item["ranks"][signal] <= cutoff
                    for signal in ("dense", "lexical")
                )
            )
            for cutoff in CUTOFFS
        },
    }
    for name in variants:
        ranks = [item["ranks"][name] for item in items if item["ranks"][name] is not None]
        out["variants"][name]["median_rank"] = sorted(ranks)[len(ranks) // 2] if ranks else None
    out["median_rank"] = {}
    for signal in ("dense", "lexical"):
        ranks = sorted(i["ranks"][signal] for i in items if i["ranks"][signal] is not None)
        out["median_rank"][signal] = ranks[len(ranks) // 2] if ranks else None
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--table", default="chunks_clause", choices=db.TABLES, help="chunk corpus the dense signal reads"
    )
    parser.add_argument("--json", metavar="PATH", help="write per-item ranks and the summary here")
    args = parser.parse_args(argv)

    gold = [
        json.loads(line)
        for line in GOLD_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    table = args.table
    items: list[dict[str, Any]] = []
    conn = db.connect()
    try:
        for item in gold:
            question = item["question"]
            dense = [
                doc
                for doc, _score in db.document_dense_scores(
                    conn,
                    embed_query(question),
                    top_chunks=DOC_CHUNKS,
                    limit=DOC_POOL,
                    table=table,
                )
            ]
            lexical = [
                doc
                for doc, _score in db.document_lexical_scores(
                    conn, question, limit=DOC_POOL, table=table
                )
            ]
            rankings = {"dense": dense, "lexical": lexical}
            ranks = {"dense": rank_of(dense, item["doc_id"]), "lexical": rank_of(lexical, item["doc_id"])}
            for name, weights in VARIANTS.items():
                ranks[name] = rank_of(weighted_rrf(rankings, weights, DOC_POOL), item["doc_id"])
            items.append({"item_id": item["item_id"], "clause": item["clause"], "ranks": ranks})
    finally:
        conn.close()

    summary = summarise(items, list(VARIANTS))
    header = f"{'variant':24s} " + " ".join(f"{'@' + str(c):>6s}" for c in CUTOFFS)
    print(f"{len(items)} gold items, {table}, dense top-{DOC_CHUNKS} chunks, pool {DOC_POOL}")
    print(f"\n{header}")
    for name in VARIANTS:
        hits = summary["variants"][name]
        print(f"{name:24s} " + " ".join(f"{hits[f'hit@{c}']:6d}" for c in CUTOFFS))
    print(f"{'best of dense/lexical':24s} " + " ".join(f"{summary['best_signal'][f'hit@{c}']:6d}" for c in CUTOFFS))

    print(f"\n{'item':5s} {'clause':28s} {'dense':>5s} {'lex':>5s} {'rrf':>5s}")
    for item in items:
        ranks = item["ranks"]
        fmt = lambda value: "-" if value is None else str(value)
        print(
            f"{item['item_id']:5s} {item['clause']:28s} {fmt(ranks['dense']):>5s}"
            f" {fmt(ranks['lexical']):>5s} {fmt(ranks['rrf 1:1 (adopted, D21)']):>5s}"
        )

    if args.json:
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "tool": "services/eval/diagnose_stage1.py",
                    "ran_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                    "chunk_table": table,
                    "doc_pool": DOC_POOL,
                    "doc_chunks": DOC_CHUNKS,
                    "rrf_k": RRF_K,
                    "gold_file_sha256": hashlib.sha256(GOLD_PATH.read_bytes()).hexdigest(),
                    "summary": summary,
                    "items": items,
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
