"""Re-grade stored answers for citation faithfulness -- no generation, no retrieval, no quota.

For every answer sentence, this checks whether at least one of the passages the model cited is
actually responsive to the sentence, using a cross-encoder support score. Run files keep a
citation as a rank + chunk id, not the passage text, so the same chunk id is looked up in the
run's chunk table. The metric definition, model and threshold are pre-registered in D32.

This is a diagnostic beside `answer_span_f1`, not a replacement for it and not legal
correctness: a cross-encoder relevance score is a support proxy, not an NLI proof, and one
cited passage must support the sentence by itself (the union of cited passages is not used).

Usage:
    uv run python -m services.eval.regrade_citations \
        docs/runs/20261128T195209Z-answers.json \
        docs/runs/20261129T133715Z-oracle20.json

Writes a derived report to `services/eval/runs/<stamp>-citation-faithfulness.json`; add
`--no-write` to print only. The source run files are never edited.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from sentence_transformers import CrossEncoder

from packages.core import db
from services.eval.metrics import (
    CITATION_METRIC_DEFINITIONS,
    METRIC_DEFINITIONS,
    answer_span_f1,
)
from services.eval.run_eval import RUNS_DIR, load_gold

MODEL_NAME = "BAAI/bge-reranker-base"
THRESHOLD = 0.5
MAX_LENGTH = 512
BATCH_SIZE = 8
# Break after a sentence end when the next non-space character starts a sentence. The split is
# published verbatim; a regex cannot know every legal abbreviation, so a reader can audit it.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])")
# The model's list answers are claims separated by " - "; each bullet is a unit, not part of one
# long sentence. Hyphenated words (non-renewal) have no spaces and are not split.
BULLET = re.compile(r"\s+-\s+")


def split_sentences(text: str) -> list[str]:
    """Split an answer into sentences and bullet claims with the fixed rules above."""
    text = " ".join(text.split())
    if not text:
        return []
    units: list[str] = []
    for chunk in BULLET.split(text):
        units.extend(SENTENCE_END.split(chunk))
    return [unit.strip(" -") for unit in units if unit.strip(" -")]


class SupportVerifier:
    """Cross-encoder support scorer; a higher score means the passage is more responsive."""

    def __init__(
        self,
        model_name: str = MODEL_NAME,
        threshold: float = THRESHOLD,
        batch_size: int = BATCH_SIZE,
        max_length: int = MAX_LENGTH,
    ) -> None:
        self.threshold = threshold
        self.batch_size = batch_size
        self.max_length = max_length
        self.model = CrossEncoder(model_name, max_length=max_length, device="cpu")

    def score(self, pairs: list[tuple[str, str]]) -> list[float]:
        """Support score for each (passage, sentence) pair, in order.

        `CrossEncoder.predict` expects (query, passage); the answer sentence is the query and
        the cited passage is the document.
        """
        if not pairs:
            return []
        inputs = [(sentence, passage) for passage, sentence in pairs]
        scores = self.model.predict(
            inputs, batch_size=self.batch_size, show_progress_bar=False
        )
        return [round(float(score), 4) for score in scores]


def _valid_ranks(row: dict[str, Any]) -> list[int]:
    """Cited ranks that address a passage actually present in this item's hits."""
    hits = row.get("hits") or []
    ranks: list[int] = []
    for value in row.get("cited_ranks") or []:
        if isinstance(value, bool):
            continue
        try:
            rank = int(value)
        except (TypeError, ValueError):
            continue
        if 1 <= rank <= len(hits) and rank not in ranks:
            ranks.append(rank)
    return sorted(ranks)


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def verify_run(
    path: Path,
    gold: dict[str, str],
    verifier: SupportVerifier,
    conn: psycopg.Connection,
) -> dict[str, Any]:
    """Re-derive answer_span_f1 and the three citation-support rates for one run."""
    run = json.loads(path.read_text(encoding="utf-8"))
    rows = run.get("items") or []
    table = run.get("chunk_table") or "chunks"
    answered = [row for row in rows if row.get("answer")]

    wanted: list[str] = []
    for row in answered:
        hits = row.get("hits") or []
        for rank in _valid_ranks(row):
            wanted.append(hits[rank - 1]["chunk_id"])
    texts = db.chunk_texts(conn, wanted, table=table)
    missing = sorted({chunk_id for chunk_id in wanted if chunk_id not in texts})
    if missing:
        raise SystemExit(
            f"{path.name}: {len(missing)} cited chunk(s) are not in {table}: {missing[:3]}"
        )

    pairs: list[tuple[str, str]] = []
    planned: list[dict[str, Any]] = []
    for row in answered:
        hits = row.get("hits") or []
        ranks = _valid_ranks(row)
        sentences = split_sentences(row["answer"])
        item: dict[str, Any] = {
            "item_id": row["item_id"],
            "answer": row["answer"],
            "answer_span_f1": answer_span_f1(row["answer"], gold.get(row["item_id"], "")),
            "grounded": bool(row.get("grounded")),
            "cited_ranks": ranks,
            "sentences": [],
        }
        for sentence in sentences:
            per_cited: list[dict[str, Any]] = []
            for rank in ranks:
                chunk_id = hits[rank - 1]["chunk_id"]
                per_cited.append({"rank": rank, "pair_index": len(pairs)})
                pairs.append((texts[chunk_id], sentence))
            item["sentences"].append({"text": sentence, "per_cited": per_cited})
        planned.append(item)

    scores = verifier.score(pairs)
    for item in planned:
        for sentence in item["sentences"]:
            per_cited = [
                {"rank": entry["rank"], "probability": scores[entry["pair_index"]]}
                for entry in sentence["per_cited"]
            ]
            sentence["per_cited"] = per_cited
            best = max(per_cited, key=lambda entry: entry["probability"]) if per_cited else None
            sentence["supported"] = bool(
                best and best["probability"] >= verifier.threshold
            )
            sentence["best_rank"] = best["rank"] if best else None
            sentence["best_probability"] = best["probability"] if best else None
        item["supported"] = bool(item["sentences"]) and all(
            sentence["supported"] for sentence in item["sentences"]
        )

    sentences_total = sum(len(item["sentences"]) for item in planned)
    sentences_supported = sum(
        1 for item in planned for sentence in item["sentences"] if sentence["supported"]
    )
    answers_supported = sum(1 for item in planned if item["supported"])
    pairs_total = sum(
        len(sentence["per_cited"]) for item in planned for sentence in item["sentences"]
    )
    pairs_supported = sum(
        1
        for item in planned
        for sentence in item["sentences"]
        for entry in sentence["per_cited"]
        if entry["probability"] >= verifier.threshold
    )
    f1 = (
        round(sum(item["answer_span_f1"] for item in planned) / len(planned), 4)
        if planned
        else None
    )
    metrics = {
        "answered": len(planned),
        "items_total": len(rows),
        "answer_span_f1": f1,
        "sentences": sentences_total,
        "supported_sentences": sentences_supported,
        "citation_sentence_support_rate": _rate(sentences_supported, sentences_total),
        "supported_answers": answers_supported,
        "citation_answer_support_rate": _rate(answers_supported, len(planned)),
        "cited_pairs": pairs_total,
        "supported_pairs": pairs_supported,
        "citation_pair_support_rate": _rate(pairs_supported, pairs_total),
    }
    return {
        "path": str(path),
        "tag": run.get("tag"),
        "mode": run.get("mode"),
        "generation_model": (run.get("generation") or {}).get("model"),
        "k": run.get("k"),
        "chunk_table": table,
        "items_total": len(rows),
        "answered": len(planned),
        "metrics": metrics,
        "items": planned,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+", metavar="RUN", help="run file(s) with stored answers")
    parser.add_argument("--model", default=MODEL_NAME, help="cross-encoder support model")
    parser.add_argument(
        "--threshold", type=float, default=THRESHOLD, help="support score cutoff"
    )
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument("--out", type=Path, help="report path (default: services/eval/runs)")
    parser.add_argument("--no-write", action="store_true", help="print only")
    args = parser.parse_args(argv)

    gold = {item["item_id"]: item["expected_text"] for item in load_gold()}
    verifier = SupportVerifier(args.model, args.threshold, args.batch_size)
    conn = db.connect()
    try:
        reports = [
            verify_run(Path(raw), gold, verifier, conn) for raw in args.runs
        ]
    finally:
        conn.close()

    for report in reports:
        metrics = report["metrics"]
        print(
            f"== {Path(report['path']).name}  mode={report['mode']}  "
            f"answered={metrics['answered']}/{metrics['items_total']}"
        )
        print(f"   answer_span_f1 (mean over answered): {metrics['answer_span_f1']}")
        print(
            f"   citation sentence support: {metrics['supported_sentences']}/"
            f"{metrics['sentences']} = {metrics['citation_sentence_support_rate']}"
        )
        print(
            f"   citation answer support (every sentence): {metrics['supported_answers']}/"
            f"{metrics['answered']} = {metrics['citation_answer_support_rate']}"
        )
        print(
            f"   citation pair support: {metrics['supported_pairs']}/"
            f"{metrics['cited_pairs']} = {metrics['citation_pair_support_rate']}"
        )
        for item in report["items"]:
            supported = sum(1 for sentence in item["sentences"] if sentence["supported"])
            print(
                f"     {item['item_id']:<6} f1={item['answer_span_f1']:.4f}  "
                f"sentences={len(item['sentences'])}  supported={supported}"
            )
        print()

    if args.no_write:
        return 0
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = args.out or RUNS_DIR / f"{stamp}-citation-faithfulness.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "tag": "citation-faithfulness",
        "ran_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "verifier": {
            "model": args.model,
            "model_type": "cross-encoder relevance/support score, not NLI entailment",
            "threshold": args.threshold,
            "max_length": MAX_LENGTH,
            "batch_size": args.batch_size,
            "device": "cpu",
            "input": (
                "answer sentence (query) against the cited passage's text fetched by chunk_id "
                "from the run's chunk table (document, truncated at max_length)"
            ),
            "score": (
                "sigmoid relevance from the cross-encoder; higher means the passage is more "
                "responsive to the sentence"
            ),
        },
        "metric_definitions": {
            "answer_span_f1": METRIC_DEFINITIONS["answer_span_f1"],
            **CITATION_METRIC_DEFINITIONS,
        },
        "runs": reports,
    }
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
