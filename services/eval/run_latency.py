"""Retrieval latency under concurrency, at the adopted clause default (D29).

Every other retrieval run in this project is single-threaded, so the published numbers have no
p50/p95 under load. This module measures exactly that, with no API call and no quota: each
request is one `retrieve(question, k, retriever="hybrid", table="chunks_clause")` call — the same
function `/ask` uses (D4) — issued by `W` worker threads over the frozen gold questions.

Pre-registered in D29 before the first run:

- metric: wall-clock `latency_ms` per request, **nearest-rank** p50/p95/p99;
- protocol: all 30 gold questions × `--reps 3` per configuration, `W ∈ {1, 2, 4, 8}`, two
  connection arms (`reused`, `per_request` — what `get_conn` does today), warm embedder,
  5 discarded warm-up requests per arm, and a serial baseline pass that is not sampled;
- invalidation, **as amended before the second run (D29 amendment)**: a run is published only
  with zero errors and at most 1% of requests returning a different chunk-id *set* than the
  serial baseline. "Differs" means the set, because a reordered RRF tie is the same retrieval;
  tie order is recorded separately and reported, never enforced. The first run, judged by the
  original exact-sequence rule, was invalid and never published.

The run file keeps one row per request — arm, workers, rep, item, latency, ok/error, set and
order equivalence, and the hash of its chunk ids beside the hash of its baseline's — so a
percentile and any differing request can be re-derived without re-running anything.

Usage:
    uv run python -m services.eval.run_latency
    uv run python -m services.eval.run_latency --workers 1,4,8 --reps 2 --tag latency40
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import queue
import threading
import time
from datetime import UTC, datetime
from typing import Any

import psycopg

from packages.core import db, settings
from packages.core.retrieve import DEFAULT_CHUNK_TABLE, DEFAULT_K, retrieve, warm
from services.eval.run_eval import MANIFEST_PATH, REPO, RUNS_DIR, load_gold

ARMS = ("reused", "per_request")
DEFAULT_WORKERS = "1,2,4,8"
WARMUP_REQUESTS = 5

# D29 amendment, stated as the decision states it: at most 1% of requests may differ in chunk set.
# The run file publishes the equivalent rate floor (0.99) beside the measured rate.
MAX_DIFFERING_SHARE = 0.01


# --- the rule, and the evidence it is read from -------------------------------------------------


def _equivalence(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts and rates for one set of requests: a configuration, or the whole run.

    The single implementation of this arithmetic, so a configuration's rate and the run's verdict
    cannot disagree, and `differing` carries the rows themselves so they can be named rather than
    merely counted.
    """
    ok = [row for row in rows if row["ok"]]
    differing = [row for row in ok if not row["identical_to_serial_set"]]
    order_matches = sum(1 for row in ok if row["identical_to_serial_order"])
    return {
        "requests": len(rows),
        "ok": len(ok),
        "errors": len(rows) - len(ok),
        "differing_set": len(differing),
        "differing": differing,
        "set_equivalence_rate": round((len(ok) - len(differing)) / len(ok), 4) if ok else None,
        "order_equivalence_rate": round(order_matches / len(ok), 4) if ok else None,
    }


def _is_valid(counts: dict[str, Any]) -> bool:
    """D29's amended rule: zero errors, and at most 1% of requests with a different chunk set.

    The comparison uses the unrounded fraction, so a small sample cannot round its way into
    validity; the rate above is rounded for publication only.
    """
    if counts["errors"] or not counts["ok"]:
        return False
    return (counts["ok"] - counts["differing_set"]) / counts["ok"] >= 1 - MAX_DIFFERING_SHARE


# --- measurement -------------------------------------------------------------------------------


def _sha(chunk_ids: list[str]) -> str:
    """One hash for both sides of the comparison: a row's ids and its baseline's ids."""
    return hashlib.sha256(",".join(chunk_ids).encode("utf-8")).hexdigest()


def _percentiles(latencies: list[float]) -> dict[str, float | None]:
    """Nearest-rank p50/p95/p99 and the maximum (D29): no interpolation, so each percentile is an
    observed request."""
    if not latencies:  # every request failed: no sample, no percentile
        keys = ("latency_ms_p50", "latency_ms_p95", "latency_ms_p99", "latency_ms_max")
        return dict.fromkeys(keys)
    ordered = sorted(latencies)

    def at(percent: int) -> float:
        return round(ordered[max(0, math.ceil(percent / 100 * len(ordered)) - 1)], 1)

    return {
        "latency_ms_p50": at(50),
        "latency_ms_p95": at(95),
        "latency_ms_p99": at(99),
        "latency_ms_max": round(ordered[-1], 1),
    }


def _close(conn: psycopg.Connection | None) -> None:
    """Close without letting a broken pooled connection end the run."""
    if conn is not None:
        try:
            conn.close()
        except psycopg.Error:
            pass


def _serial_baseline(
    items: list[dict[str, Any]], k: int, table: str
) -> dict[str, list[str]]:
    """Chunk ids for each question with one worker, to check results survive concurrency."""
    baseline: dict[str, list[str]] = {}
    conn = db.connect()
    try:
        for item in items:
            hits = retrieve(item["question"], k=k, conn=conn, retriever="hybrid", table=table)
            baseline[item["item_id"]] = [hit["chunk_id"] for hit in hits]
    finally:
        _close(conn)
    return baseline


def _warm_up(arm: str, items: list[dict[str, Any]], k: int, table: str) -> None:
    """Spend a few requests so first-touch costs are not measured as latency."""
    pooled = db.connect() if arm == "reused" else None
    try:
        for item in items[:WARMUP_REQUESTS]:
            own = pooled if pooled is not None else db.connect()
            try:
                retrieve(item["question"], k=k, conn=own, retriever="hybrid", table=table)
            finally:
                if own is not pooled:
                    _close(own)
    finally:
        _close(pooled)


def _run_config(
    arm: str,
    workers: int,
    items: list[dict[str, Any]],
    k: int,
    table: str,
    baseline: dict[str, list[str]],
    reps: int,
) -> tuple[list[dict[str, Any]], float]:
    """Issue `reps × len(items)` requests from `workers` threads; return rows and wall seconds."""
    fresh = arm == "per_request"  # one connection per request, as /ask does today
    tasks: queue.Queue[tuple[int, dict[str, Any]]] = queue.Queue()
    for rep in range(reps):
        for item in items:
            tasks.put((rep, item))
    rows: list[dict[str, Any]] = []
    lock = threading.Lock()

    def worker() -> None:
        pooled = None if fresh else db.connect()
        try:
            while True:
                try:
                    rep, item = tasks.get_nowait()
                except queue.Empty:
                    return
                baseline_ids = baseline[item["item_id"]]
                own: psycopg.Connection | None = None
                ids: list[str] = []
                error: str | None = None
                started = time.perf_counter()
                try:
                    if fresh:
                        own = db.connect()
                        conn_used = own
                    else:
                        if pooled is None:
                            pooled = db.connect()
                        conn_used = pooled
                    hits = retrieve(
                        item["question"], k=k, conn=conn_used, retriever="hybrid", table=table
                    )
                    ids = [hit["chunk_id"] for hit in hits]
                except Exception as exc:  # noqa: BLE001 - a failed request is data, not a crash
                    error = f"{type(exc).__name__}: {exc}"
                    if not fresh:
                        _close(pooled)
                        pooled = None  # reopen at the start of this worker's next request
                latency_ms = (time.perf_counter() - started) * 1000
                _close(own)
                with lock:
                    rows.append(
                        {
                            "arm": arm,
                            "workers": workers,
                            "rep": rep,
                            "item_id": item["item_id"],
                            "latency_ms": round(latency_ms, 1),
                            "ok": error is None,
                            "identical_to_serial_order": ids == baseline_ids if not error else None,
                            "identical_to_serial_set": (
                                set(ids) == set(baseline_ids) if not error else None
                            ),
                            "chunk_ids_hash": _sha(ids) if not error else None,
                            "baseline_chunk_ids_hash": _sha(baseline_ids),
                            **({"error": error} if error else {}),
                        }
                    )
        finally:
            _close(pooled)

    started = time.perf_counter()
    threads = [threading.Thread(target=worker, daemon=True) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return rows, time.perf_counter() - started


# --- summarising -------------------------------------------------------------------------------


def summarise_config(
    rows: list[dict[str, Any]], wall_seconds: float, arm: str, workers: int
) -> dict[str, Any]:
    """Latency percentiles, throughput and equivalence for one configuration.

    No `valid` flag here: D29's amended rule is a verdict on the run, not on a configuration, and
    a configuration holding more than 1% of the run's differing requests is not by itself invalid.
    """
    counts = _equivalence(rows)
    latencies = [row["latency_ms"] for row in rows if row["ok"]]
    return {
        "arm": arm,
        "workers": workers,
        "requests": counts["requests"],
        "ok": counts["ok"],
        "errors": counts["errors"],
        **_percentiles(latencies),
        "throughput_rps": round(counts["ok"] / wall_seconds, 2) if wall_seconds > 0 else None,
        "wall_seconds": round(wall_seconds, 1),
        "differing_set": counts["differing_set"],
        "set_equivalence_rate": counts["set_equivalence_rate"],
        "order_equivalence_rate": counts["order_equivalence_rate"],
    }


def _readings(configs: list[dict[str, Any]]) -> dict[str, float | None]:
    """D29's three pre-registered comparisons, computed once so no reader has to re-derive the
    arithmetic that decides what the numbers mean. A ratio is None when its denominator is absent
    (for example when `--workers` omits W=1)."""
    by_arm = {
        arm: {config["workers"]: config for config in configs if config["arm"] == arm}
        for arm in ARMS
    }

    def ratio(numerator: float | None, denominator: float | None) -> float | None:
        return round(numerator / denominator, 2) if numerator and denominator else None

    reused_one = by_arm["reused"].get(1, {})
    readings = {
        # 1. does capacity scale with workers? throughput(W) / throughput(W=1), warm pool
        "throughput_w2_over_w1@reused": ratio(
            by_arm["reused"].get(2, {}).get("throughput_rps"), reused_one.get("throughput_rps")
        ),
        "throughput_w4_over_w1@reused": ratio(
            by_arm["reused"].get(4, {}).get("throughput_rps"), reused_one.get("throughput_rps")
        ),
        "throughput_w8_over_w1@reused": ratio(
            by_arm["reused"].get(8, {}).get("throughput_rps"), reused_one.get("throughput_rps")
        ),
        # 2. does connection setup dominate? per_request p50 over reused p50 at the same W
        "p50_per_request_over_reused@w1": ratio(
            by_arm["per_request"].get(1, {}).get("latency_ms_p50"), reused_one.get("latency_ms_p50")
        ),
    }
    # 3. is the tail stable? p95 / p50 within each configuration
    for config in configs:
        readings[f"p95_over_p50@{config['arm']}_w{config['workers']}"] = ratio(
            config["latency_ms_p95"], config["latency_ms_p50"]
        )
    return readings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workers", default=DEFAULT_WORKERS, metavar="LIST", help="concurrency levels")
    parser.add_argument("--reps", type=int, default=3, help="passes over the gold questions per level")
    parser.add_argument("--k", type=int, default=DEFAULT_K, help="chunks per request")
    parser.add_argument(
        "--chunk-table",
        default=DEFAULT_CHUNK_TABLE,
        choices=("chunks", "chunks_clause"),
        help="chunk corpus (default chunks_clause, the adopted index, D27)",
    )
    parser.add_argument("--limit", type=int, default=0, help="first N gold items only")
    parser.add_argument("--tag", default="latency40", help="label in the run filename")
    parser.add_argument("--dry-run", action="store_true", help="print metrics, write no run file")
    args = parser.parse_args(argv)

    worker_counts = sorted({int(value) for value in args.workers.split(",") if value.strip()})
    if not worker_counts or min(worker_counts) < 1:
        raise SystemExit("--workers must list positive integers")
    if args.reps < 1:
        raise SystemExit("--reps must be at least 1")

    items = load_gold(args.limit)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    print(
        f"latency run | {len(items)} questions x {args.reps} reps | workers {worker_counts} | "
        f"k={args.k} | table {args.chunk_table}"
    )
    print("warming the embedder and collecting the serial baseline ...")
    warm()
    started = time.perf_counter()
    baseline = _serial_baseline(items, args.k, args.chunk_table)

    configs: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for arm in ARMS:
        _warm_up(arm, items, args.k, args.chunk_table)
        for workers in worker_counts:
            arm_rows, wall = _run_config(
                arm, workers, items, args.k, args.chunk_table, baseline, args.reps
            )
            rows.extend(arm_rows)
            config = summarise_config(arm_rows, wall, arm, workers)
            configs.append(config)
            print(
                f"  {arm:<11} W={workers}: p50 {config['latency_ms_p50']} ms, "
                f"p95 {config['latency_ms_p95']} ms, {config['throughput_rps']} req/s, "
                f"{config['errors']} error(s), {config['differing_set']} differing set(s), "
                f"order equivalence {config['order_equivalence_rate']}"
            )
    seconds = time.perf_counter() - started

    counts = _equivalence(rows)
    valid = _is_valid(counts)
    for row in counts["differing"]:
        print(
            f"  differing set: {row['arm']} W={row['workers']} rep {row['rep']} "
            f"{row['item_id']}: {row['latency_ms']} ms, hash {(row['chunk_ids_hash'] or '')[:12]}"
            f" vs baseline {(row['baseline_chunk_ids_hash'] or '')[:12]}"
        )
    outcome = "valid" if valid else "INVALID: no latency number is published"
    print(
        f"\nD29 amendment: {counts['errors']} error(s), {counts['differing_set']}/{counts['ok']} "
        f"request(s) with a different chunk set (at most {MAX_DIFFERING_SHARE:.0%} allowed) "
        f"-> {outcome}"
    )

    run = {
        "tag": args.tag,
        "mode": "latency",
        "context": "retrieval only: one retrieve() call per request, no generation, no API calls",
        "ran_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "k": args.k,
        "embed_model": settings.embed_model(),
        "retriever": "hybrid",
        "chunk_table": args.chunk_table,
        "reps": args.reps,
        "workers": worker_counts,
        "arms": {
            "reused": "one connection per worker, reused for its requests (warm pool shape)",
            "per_request": "connection opened per request and closed after it, which /ask does today",
        },
        "metric_definitions": {
            "latency_ms": "wall clock from just before the request's retrieve() to the last chunk "
            "id it returns; a reused connection is already open, a per_request request includes "
            "opening its own; connection close and generation excluded",
            "percentile": "nearest-rank on the sorted sample: sorted[ceil(p/100*n)-1], no "
            "interpolation, so each published percentile is an observed request",
            "throughput_rps": "successful requests / wall seconds for the configuration",
            "set_equivalence_rate": "share of requests whose chunk_id SET equals the serial "
            "baseline for that question; this is the invalidation criterion (D29 amendment)",
            "order_equivalence_rate": "share of requests whose chunk_id SEQUENCE equals the "
            "baseline; reported, not enforced, because RRF ties reorder under concurrency without "
            "changing which passages were retrieved",
        },
        "protocol": {
            "questions": len(items),
            "requests_per_config": len(items) * args.reps,
            "warmup_requests_discarded_per_arm": WARMUP_REQUESTS,
            "serial_baseline": "one pass over the questions on one connection, not sampled",
        },
        "hardware": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
            "note": "single host, CPU-only embedder, Neon free tier over the public internet; "
            "absolute values belong to this machine and link",
        },
        "gold": {
            "path": manifest["gold"]["path"],
            "count": len(items),
            "sha256": manifest["gold"]["sha256"],
            "built_at_utc": manifest["gold"].get("built_at_utc"),
        },
        "readings": _readings(configs),
        "configs": configs,
        "validity": {
            "criterion": "D29 amendment: zero errors, and a set-equivalence rate at or above the "
            "tolerance against the serial baseline (at most 1% of requests differing); order "
            "equivalence is reported, never enforced",
            "requests_compared": counts["ok"],
            "errors": counts["errors"],
            "differing_set": counts["differing_set"],
            "set_equivalence_rate": counts["set_equivalence_rate"],
            "order_equivalence_rate": counts["order_equivalence_rate"],
            "tolerance": 1 - MAX_DIFFERING_SHARE,
            "valid": valid,
        },
        "wall_seconds": round(seconds, 1),
        "unmeasured": [
            "generation latency (no generation in this measurement)",
            "HTTP/server-side overhead (in-process call, no uvicorn)",
            "deployment latency (one host, one database endpoint)",
            "other depths and other corpora (only the adopted k=40 clause default was measured)",
        ],
        "items": rows,
    }

    print(f"\ntotal wall {run['wall_seconds']} s | {len(rows)} requests")
    if args.dry_run:
        print("--dry-run: no run file written")
        return 0

    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = RUNS_DIR / f"{stamp}-{args.tag}.json"
    path.write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {path.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
