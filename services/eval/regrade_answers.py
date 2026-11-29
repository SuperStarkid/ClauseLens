"""Re-grade the answers already stored in a run file with the current answer metrics.

`services/eval/runs/` records every answer's text, so a new answer metric can be applied to a
past run **without spending quota** -- the same re-derivation rule `report.py` follows for
retrieval. Only the metric definition changes; no model call is made and no gold item is edited
(the gold hash is re-checked before anything is scored).

This is how the graded `answer_span_f1` (D22) can be published against the 2026-11-28 answer run,
which was quota-limited to 12 of 30 items: the graded number is real, but it still describes a
12-item sample, so `answer_coverage` is printed with it.

Usage:
    uv run python -m services.eval.regrade_answers docs/runs/20261128T195209Z-answers.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from services.eval.metrics import (
    GRADED_HIT_THRESHOLD,
    answer_span_f1,
    summarise_answers,
    wilson_interval,
)
from services.eval.run_eval import load_gold


def regrade(path: Path) -> dict[str, Any]:
    """Recompute the answer metrics of one run from its stored answers and the frozen gold."""
    run = json.loads(path.read_text(encoding="utf-8"))
    expected = {item["item_id"]: item["expected_text"] for item in load_gold()}
    rows: list[dict[str, Any]] = []
    for row in run.get("items") or []:
        graded = dict(row)
        if row.get("answer"):
            gold = expected.get(row["item_id"], "")
            f1 = answer_span_f1(row["answer"], gold)
            graded["answer_span_f1"] = f1
            graded["answer_span_hit"] = f1 >= GRADED_HIT_THRESHOLD
        rows.append(graded)
    return {"run": run, "metrics": summarise_answers(rows), "rows": rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+", metavar="RUN", help="run file(s) with stored answers")
    args = parser.parse_args(argv)

    for raw in args.runs:
        path = Path(raw)
        out = regrade(path)
        metrics = out["metrics"]
        run = out["run"]
        answered = metrics["answered"]
        items = run.get("metrics", {}).get("items") or len(out["rows"])
        model = (run.get("generation") or {}).get("model")
        print(f"== {path.name}  mode={run.get('mode')}  generation={model}")
        print(f"   coverage: {answered}/{items} answered (quota-limited runs stay partial)")
        print(f"   answer_span_f1 (mean over answered): {metrics['answer_span_f1']}")
        for key, label in (
            ("answer_span_hit", f"answer_span_hit@{GRADED_HIT_THRESHOLD} (all items)"),
            ("answer_span_hit_answered", f"answer_span_hit@{GRADED_HIT_THRESHOLD} (answered)"),
            ("answer_containment", "legacy verbatim containment (all items)"),
        ):
            denom = answered if key.endswith("_answered") else items
            hits = round(metrics[key] * denom)
            lo, hi = wilson_interval(hits, denom)
            print(f"   {label}: {metrics[key]}  CI95%=[{lo:.4f},{hi:.4f}]")
        graded = [row for row in out["rows"] if row.get("answer")]
        if graded:
            print("   per item:")
            for row in graded:
                print(
                    f"     {row['item_id']:<6} f1={row.get('answer_span_f1', 0.0):.4f}"
                    f"  verbatim={bool(row.get('answer_contains_expected'))}"
                    f"  cited_page={bool(row.get('cited_expected_page'))}"
                )
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
