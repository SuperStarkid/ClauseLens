"""Paired answer comparison between two recorded run files (graded, D22).

`compare_runs.py` pairs two runs on *retrieval* outcomes (contract hit, clause page), which every
item has. Answer outcomes exist only for the items the provider actually returned, so an answer
comparison has to pair a smaller set: the gold items that **both** runs answered. That set is
printed first, because the rates below describe it and not the full gold set.

Both sides are re-graded from the stored answer text against the frozen gold with the current
`answer_span_f1`, so a run written before D22 can be compared without spending quota and without
trusting a stored summary. Report, per side, the mean graded F1 and the hit rate at the 0.5
threshold with Wilson intervals; then a McNemar test on the paired hit outcomes and a paired
bootstrap interval for the mean-F1 difference.

The intended use is the question oracle mode exists for (D16): the same model and prompt with
retrieved context versus with the gold page's text. If oracle F1 is far above the retrieval run's
on the same items, the answer step is not the bottleneck; if the two are close, it is.

Reads run files and the gold set only -- no database, no API calls, no quota.

Usage:
    uv run python -m services.eval.compare_answers A.json B.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from services.eval.compare_runs import _bootstrap_diff, _mcnemar
from services.eval.metrics import GRADED_HIT_THRESHOLD, answer_span_f1, wilson_interval
from services.eval.run_eval import load_gold


def _graded(path: Path, expected: dict[str, str]) -> dict[str, dict[str, object]]:
    """Per-item graded answer outcome for the items this run answered."""
    run = json.loads(path.read_text(encoding="utf-8"))
    rows: dict[str, dict[str, object]] = {}
    for row in run.get("items") or []:
        answer = row.get("answer") or ""
        if not answer.strip():
            continue
        f1 = answer_span_f1(answer, expected.get(row["item_id"], ""))
        rows[row["item_id"]] = {
            "f1": f1,
            "hit": 1 if f1 >= GRADED_HIT_THRESHOLD else 0,
            "cited_page": bool(row.get("cited_expected_page")),
        }
    return rows


def _describe(path: Path, rows: dict[str, dict[str, object]]) -> str:
    run = json.loads(path.read_text(encoding="utf-8"))
    gen = run.get("generation") or {}
    items = len(run.get("items") or [])
    return (
        f"{path.name}  mode={run.get('mode')}  model={gen.get('model')}  "
        f"answered={len(rows)}/{items}"
    )


def compare(path_a: Path, path_b: Path) -> int:
    expected = {item["item_id"]: item["expected_text"] for item in load_gold()}
    gold_total = len(expected)
    a = _graded(path_a, expected)
    b = _graded(path_b, expected)
    common = sorted(set(a) & set(b))
    if not common:
        print("no items answered by both runs -- nothing to pair")
        return 1

    print(f"== {path_a.name}  vs  {path_b.name}")
    print(f"   A: {_describe(path_a, a)}")
    print(f"   B: {_describe(path_b, b)}")
    print(f"   paired items (answered by both): {len(common)} of {gold_total} gold items")
    print()

    f1_a = [float(a[i]["f1"]) for i in common]
    f1_b = [float(b[i]["f1"]) for i in common]
    mean_a = sum(f1_a) / len(f1_a)
    mean_b = sum(f1_b) / len(f1_b)
    obs, lo, hi = _bootstrap_diff(f1_a, f1_b)
    print(f"  mean answer_span_f1            A={mean_a:.4f}  B={mean_b:.4f}")
    print(
        f"  paired f1 difference           diff={obs:+.4f}  bootstrap95%=[{lo:+.4f},{hi:+.4f}]"
    )

    hits_a = [int(a[i]["hit"]) for i in common]
    hits_b = [int(b[i]["hit"]) for i in common]
    bb = sum(1 for x, y in zip(hits_a, hits_b) if x == 1 and y == 0)
    cc = sum(1 for x, y in zip(hits_a, hits_b) if x == 0 and y == 1)
    ci_a = wilson_interval(sum(hits_a), len(hits_a))
    ci_b = wilson_interval(sum(hits_b), len(hits_b))
    print(
        f"  answer_span_hit@{GRADED_HIT_THRESHOLD}            "
        f"A={sum(hits_a)}/{len(hits_a)} CI=[{ci_a[0]:.4f},{ci_a[1]:.4f}]  "
        f"B={sum(hits_b)}/{len(hits_b)} CI=[{ci_b[0]:.4f},{ci_b[1]:.4f}]"
    )
    print(f"  McNemar                        b={bb} c={cc}  p={_mcnemar(bb, cc):.4f}")
    print()
    print(f"  {'item':<8} {'f1_A':>7} {'f1_B':>7}  hit_A hit_B  cited_page_A cited_page_B")
    for item in common:
        print(
            f"  {item:<8} {float(a[item]['f1']):7.4f} {float(b[item]['f1']):7.4f}"
            f"  {int(a[item]['hit']):^5} {int(b[item]['hit']):^5}"
            f"  {'yes' if a[item]['cited_page'] else 'no':^12} {'yes' if b[item]['cited_page'] else 'no':^12}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run_a", metavar="A", help="run file treated as A")
    parser.add_argument("run_b", metavar="B", help="run file treated as B")
    args = parser.parse_args(argv)
    return compare(Path(args.run_a), Path(args.run_b))


if __name__ == "__main__":
    raise SystemExit(main())
