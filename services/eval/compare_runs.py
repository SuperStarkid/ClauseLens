"""Compare two committed run files on paired gold items (Week 2 comparisons).

Reads two run files and reports, for each metric, the per-run rate and a paired test on the
item-level outcomes: McNemar's test for binary hit/miss (contract hit, clause page) and a
paired bootstrap confidence interval for the rate difference. Reads run files only -- no
database, no API, no quota.

Usage:
    uv run python -m services.eval.compare_runs A.json B.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path
from typing import Any

from services.eval.metrics import wilson_interval


def _by_item(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["item_id"]: row for row in (run.get("items") or [])}


def _hit(row: dict[str, Any], k: int) -> int:
    pr = row.get("page_rank")
    return 1 if (pr is not None and pr <= k) else 0


def _contract(row: dict[str, Any], k: int) -> int:
    dr = row.get("doc_rank")
    return 1 if (dr is not None and dr <= k) else 0


def _mcnemar(b: int, c: int) -> float:
    """McNemar p-value for the discordant pair counts.

    Uses scipy's chi-square survival when scipy is available. The fallback is the
    equivalent normal approximation (chi-square with 1 df is the square of a standard
    normal), with the same continuity correction, so the two agree to floating point
    and the tool keeps working on a base install without scipy.
    """
    if b + c == 0:
        return 1.0
    stat = (abs(b - c) - 1) ** 2 / (b + c)
    try:
        from scipy.stats import chi2

        return float(chi2.sf(stat, 1))
    except ImportError:
        # chi-square with 1 df == square of a standard normal; same continuity correction.
        return float(math.erfc(math.sqrt(stat) / math.sqrt(2.0)))


def _bootstrap_diff(
    a_vals: list[float], b_vals: list[float], n_boot: int = 2000, seed: int = 0
) -> tuple[float, float, float]:
    """Observed mean difference and its 95% paired-bootstrap interval.

    Takes floats as well as 0/1 hits: `compare_answers.py` passes graded F1 values through it.
    """
    rng = random.Random(seed)
    n = len(a_vals)
    diffs = []
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        da = sum(a_vals[i] for i in idx) / n
        db = sum(b_vals[i] for i in idx) / n
        diffs.append(da - db)
    diffs.sort()
    lo = diffs[int(0.025 * n_boot)]
    hi = diffs[int(0.975 * n_boot)]
    obs = sum(a_vals) / n - sum(b_vals) / n
    return obs, lo, hi


def _model_metadata(run: dict[str, Any]) -> str:
    parts = []
    if run.get("ran_at_utc"):
        parts.append(f"ran_at={run['ran_at_utc']}")
    if run.get("embed_model"):
        parts.append(f"embed={run['embed_model']}")
    if run.get("retriever"):
        parts.append(f"retriever={run['retriever']}")
    gen = run.get("generation") or {}
    if gen.get("model"):
        parts.append(f"generation={gen['model']}")
    if run.get("k") is not None:
        parts.append(f"k={run['k']}")
    if run.get("scope"):
        parts.append(f"scope={run['scope']}")
    if run.get("name_contract") is not None:
        parts.append(f"name_contract={run['name_contract']}")
    return ", ".join(parts) if parts else "(no model metadata recorded)"


def compare(path_a: Path, path_b: Path, k: int = 8) -> int:
    ra = json.loads(path_a.read_text(encoding="utf-8"))
    rb = json.loads(path_b.read_text(encoding="utf-8"))
    ia = _by_item(ra)
    ib = _by_item(rb)
    common = sorted(set(ia) & set(ib))
    if not common:
        print("no common items")
        return 1

    print(f"== {path_a.name}  vs  {path_b.name}  ({len(common)} paired items, k={k})")
    print(f"   A model metadata: {_model_metadata(ra)}")
    print(f"   B model metadata: {_model_metadata(rb)}")

    for label, fn in (("contract hit", _contract), ("clause page", _hit)):
        a = [fn(ia[i], k) for i in common]
        b = [fn(ib[i], k) for i in common]
        # McNemar: b = A=1,B=0 ; c = A=0,B=1
        bb = sum(1 for x, y in zip(a, b) if x == 1 and y == 0)
        cc = sum(1 for x, y in zip(a, b) if x == 0 and y == 1)
        obs, lo, hi = _bootstrap_diff(a, b)
        ci_a = wilson_interval(sum(a), len(a))
        ci_b = wilson_interval(sum(b), len(b))
        print(
            f"  {label:<14} "
            f"A={sum(a)}/{len(a)} CI=[{ci_a[0]:.4f},{ci_a[1]:.4f}]  "
            f"B={sum(b)}/{len(b)} CI=[{ci_b[0]:.4f},{ci_b[1]:.4f}]  "
            f"diff={obs:+.4f}  bootstrap95%=[{lo:+.4f},{hi:+.4f}]  "
            f"McNemar b={bb} c={cc} p={_mcnemar(bb, cc):.4f}"
        )

        print()
    return 0


def compare_arms(path: Path, k: int = 8) -> int:
    """Compare a reranked run against its own baseline arm (D25), from one run file.

    `run_eval --rerank` records both orderings of the *same* candidate pool: `page_rank` after the
    cross-encoder, `baseline_page_rank` in the original RRF order. Comparing them in one file is
    the pre-registered test, and it cannot drift the way two retrievals could.
    """
    run = json.loads(path.read_text(encoding="utf-8"))
    rows = [row for row in (run.get("items") or []) if "baseline_page_rank" in row]
    if not rows:
        print(f"{path.name} has no baseline arm; run the eval with --rerank (D25)")
        return 1

    print(f"== {path.name}: rerank vs baseline arm of the same pool ({len(rows)} items, k={k})")
    print(f"   {_model_metadata(run)}, rerank={run.get('rerank', {}).get('model')}")
    for label, reranked_key, baseline_key in (
        ("contract hit", "doc_rank", "baseline_doc_rank"),
        ("clause page", "page_rank", "baseline_page_rank"),
    ):
        a = [1 if (row.get(reranked_key) or 99) <= k else 0 for row in rows]
        b = [1 if (row.get(baseline_key) or 99) <= k else 0 for row in rows]
        bb = sum(1 for x, y in zip(a, b) if x == 1 and y == 0)
        cc = sum(1 for x, y in zip(a, b) if x == 0 and y == 1)
        obs, lo, hi = _bootstrap_diff(a, b)
        ci_a = wilson_interval(sum(a), len(a))
        ci_b = wilson_interval(sum(b), len(b))
        print(
            f"  {label:<14} rerank={sum(a)}/{len(a)} CI=[{ci_a[0]:.4f},{ci_a[1]:.4f}]  "
            f"baseline={sum(b)}/{len(b)} CI=[{ci_b[0]:.4f},{ci_b[1]:.4f}]  "
            f"diff={obs:+.4f}  bootstrap95%=[{lo:+.4f},{hi:+.4f}]  "
            f"McNemar b={bb} c={cc} p={_mcnemar(bb, cc):.4f}"
        )
    print()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run_a", metavar="A", nargs="?")
    parser.add_argument("run_b", metavar="B", nargs="?")
    parser.add_argument("--k", type=int, default=8)
    parser.add_argument(
        "--arm-baseline",
        action="store_true",
        help="compare one reranked run file against its own baseline arm (D25); pass only A",
    )
    args = parser.parse_args(argv)
    if args.arm_baseline:
        if not args.run_a or args.run_b:
            parser.error("--arm-baseline takes exactly one run file")
        return compare_arms(Path(args.run_a), args.k)
    if not args.run_a or not args.run_b:
        parser.error("pass two run files, or one with --arm-baseline")
    return compare(Path(args.run_a), Path(args.run_b), args.k)


if __name__ == "__main__":
    raise SystemExit(main())
