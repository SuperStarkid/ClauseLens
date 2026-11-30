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
  tie order is recorded separately (`identical_to_serial_order`) and reported, never enforced.
  The first run, judged by the original exact-sequence rule, was invalid and never published.

The run file keeps one row per request (arm, workers, rep, item, latency, ok, set and order
equivalence, the chunk-id hashes of the result and of its baseline) so a percentile can be
re-derived without re-running anything.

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
SET_EQUIVALENCE_TOLERANCE = 0.99  # D29 amendment: at most 1% of requests may differ in set


def _percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile on the sorted sample; no interpolation (D29)."""
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(p / 100 * len(ordered)) - 1)
    return round(ordered[index], 1)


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
        conn.close()
    return baseline


def _warm_up(arm: str, items: list[dict[str, Any]], k: int, table: str) -> None:
    """Send a few requests so the measurement does not include first-touch costs."""
    conn = db.connect() if arm == "reused" else None
    try:
        for item in items[:WARMUP_REQUESTS]:
            own = conn or db.connect()
            try:
                retrieve(item["question"], k=k, conn=own, retriever="hybrid", table=table)
            finally:
                if own is not conn:
                    own.close()
    finally:
        if conn is not None:
            conn.close()


def _run_config(
    arm: str,
    workers: int,
    items: list[dict[str, Any]],
    k: int,
    table: str,
    baseline: dict[str, list[str]],
    baseline_hashes: dict[str, str],
    reps: int,
) -> tuple[list[dict[str, Any]], float]:
    """Issue `reps × len(items)` requests from `workers` threads; return rows and wall seconds."""
    tasks: queue.Queue[tuple[int, dict[str, Any]]] = queue.Queue()
    for rep in range(reps):
        for item in items:
            tasks.put((rep, item))
    rows: list[dict[str, Any]] = []
    lock = threading.Lock()

    def worker() -> None:
        conn = db.connect() if arm == "reused" else None
        try:
            while True:
                try:
                    rep, item = tasks.get_nowait()
                except queue.Empty:
                    return
                own = conn
                identical_seq: bool | None = None
                identical_set: bool | None = None
                chunk_hash: str | None = None
                error: str | None = None
                started = time.perf_counter()
                try:
                    if arm == "per_request":
                        own = db.connect()
                    assert own is not None
                    hits = retrieve(
                        item["question"], k=k, conn=own, retriever="hybrid", table=table
                    )
                    ids = [hit["chunk_id"] for hit in hits]
                    baseline_ids = baseline[item["item_id"]]
                    identical_seq = ids == baseline_ids
                    identical_set = set(ids) == set(baseline_ids)
                    chunk_hash = hashlib.sha256(
                        ",".join(ids).encode("utf-8")
                    ).hexdigest()
                except Exception as exc:  # noqa: BLE001 - a failed request is data, not a crash
                    error = f"{type(exc).__name__}: {exc}"
                    if arm == "reused" and conn is not None:
                        # A dropped pooled connection would otherwise fail every later request
                        # on this worker; reopen once and keep the run alive.
                        try:
                            conn.close()
                        except psycopg.Error:
                            pass
                        try:
                            conn = db.connect()
                        except psycopg.Error:
                            conn = None
                elapsed = (time.perf_counter() - started) * 1000
                if arm == "per_request" and own is not None:
                    own.close()
                with lock:
                    rows.append(
                        {
                            "arm": arm,
                            "workers": workers,
                            "rep": rep,
                            "item_id": item["item_id"],
                            "latency_ms": round(elapsed, 1),
                            "ok": error is None,
                            "identical_to_serial_order": identical_seq,
                            "identical_to_serial_set": identical_set,
                            "chunk_ids_hash": chunk_hash,
                            "baseline_chunk_ids_hash": baseline_hashes[item["item_id"]],
                            **({"error": error} if error else {}),
                        }
                    )
        finally:
            if conn is not None:
                try:
                    conn.close()
                except psycopg.Error:
                    pass

    started = time.perf_counter()
    threads = [threading.Thread(target=worker, daemon=True) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return rows, time.perf_counter() - started


def summarise_config(
    rows: list[dict[str, Any]], wall_seconds: float, arm: str, workers: int
) -> dict[str, Any]:
    """Latency percentiles, throughput and the equivalence check for one configuration."""
    ok = [row for row in rows if row["ok"]]
    latencies = [row["latency_ms"] for row in ok]
    equivalent_set = sum(1 for row in ok if row.get("identical_to_serial_set"))
    equivalent_order = sum(1 for row in ok if row.get("identical_to_serial_order"))
    return {
        "arm": arm,
        "workers": workers,
        "requests": len(rows),
        "ok": len(ok),
        "errors": len(rows) - len(ok),
        "latency_ms_p50": _percentile(latencies, 50),
        "latency_ms_p95": _percentile(latencies, 95),
        "latency_ms_p99": _percentile(latencies, 99),
        "latency_ms_max": round(max(latencies), 1) if latencies else None,
        "latency_ms_mean": round(sum(latencies) / len(latencies), 1) if latencies else None,
        "throughput_rps": round(len(ok) / wall_seconds, 2) if wall_seconds > 0 else None,
        "wall_seconds": round(wall_seconds, 1),
        "equivalence_rate": round(equivalent_set / len(ok), 4) if ok else None,
        "order_equivalence_rate": round(equivalent_order / len(ok), 4) if ok else None,
    }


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
    baseline_hashes = {
        item_id: hashlib.sha256(",".join(ids).encode("utf-8")).hexdigest()
        for item_id, ids in baseline.items()
    }

    configs: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for arm in ARMS:
        _warm_up(arm, items, args.k, args.chunk_table)
        for workers in worker_counts:
            arm_rows, wall = _run_config(
                arm,
                workers,
                items,
                args.k,
                args.chunk_table,
                baseline,
                baseline_hashes,
                args.reps,
            )
            rows.extend(arm_rows)
            config = summarise_config(arm_rows, wall, arm, workers)
            configs.append(config)
            print(
                f"  {arm:<11} W={workers}: p50 {config['latency_ms_p50']} ms, "
                f"p95 {config['latency_ms_p95']} ms, {config['throughput_rps']} req/s, "
                f"{config['errors']} error(s), set equivalence {config['equivalence_rate']}, "
                f"order equivalence {config['order_equivalence_rate']}"
            )
    seconds = time.perf_counter() - started

    metrics: dict[str, Any] = {}
    for config in configs:
        prefix = f"{config['arm']}_w{config['workers']}"
        for field in (
            "latency_ms_p50",
            "latency_ms_p95",
            "latency_ms_p99",
            "throughput_rps",
            "equivalence_rate",
            "order_equivalence_rate",
        ):
            metrics[f"{field}@{prefix}"] = config[field]

    # Pre-registered readings (D29), computed here so the run file cannot be read against a
    # different arithmetic later. Ratios are None when their denominator is missing or zero.
    reused = {config["workers"]: config for config in configs if config["arm"] == "reused"}
    per_request = {config["workers"]: config for config in configs if config["arm"] == "per_request"}
    base = reused.get(1)
    scaling = None
    if base and base.get("throughput_rps") and 4 in reused:
        scaling = round((reused[4]["throughput_rps"] or 0) / base["throughput_rps"], 2)
    connect_overhead = None
    if base and base.get("latency_ms_p50") and per_request.get(1, {}).get("latency_ms_p50"):
        connect_overhead = round(
            per_request[1]["latency_ms_p50"] / base["latency_ms_p50"], 2
        )
    tail_ratios = {
        f"{config['arm']}_w{config['workers']}": (
            round(config["latency_ms_p95"] / config["latency_ms_p50"], 2)
            if config["latency_ms_p95"] and config["latency_ms_p50"]
            else None
        )
        for config in configs
    }
    metrics.update(
        {
            "throughput_ratio_w4_over_w1@reused": scaling,
            "p50_ratio_per_request_over_reused@w1": connect_overhead,
            **{f"p95_over_p50@{key}": value for key, value in tail_ratios.items()},
        }
    )

    # Validity, per D29's amended equivalence rule: no errors, and at least 99% of requests return
    # the same chunk set as the serial baseline. Set membership — not tie order — is enforced,
    # because a reordered tie is the same retrieval and a different member is not.
    ok_rows = [row for row in rows if row["ok"]]
    errors = len(rows) - len(ok_rows)
    differing = [row for row in ok_rows if row.get("identical_to_serial_set") is False]
    set_rate = round((len(ok_rows) - len(differing)) / len(ok_rows), 4) if ok_rows else None
    order_rate = (
        round(sum(1 for row in ok_rows if row.get("identical_to_serial_order")) / len(ok_rows), 4)
        if ok_rows
        else None
    )
    valid = errors == 0 and set_rate is not None and set_rate >= SET_EQUIVALENCE_TOLERANCE
    for row in differing:
        print(
            f"  differing set: {row['arm']} W={row['workers']} rep {row['rep']} "
            f"{row['item_id']}: {row['latency_ms']} ms, hash {row['chunk_ids_hash'][:12]} vs "
            f"baseline {row['baseline_chunk_ids_hash'][:12]}"
        )
    if not valid:
        print(
            f"\nINVALIDATION: {errors} error(s), {len(differing)}/{len(ok_rows)} request(s) with a "
            f"different chunk set (tolerance {SET_EQUIVALENCE_TOLERANCE}), so no latency number "
            "is published (D29)."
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
            "per_request": "connection opened and closed per request (what /ask does today)",
        },
        "metric_definitions": {
            "latency_ms": "wall clock around retrieve(question, k, conn=..., table=...), query "
            "embedding and database round trips included, generation excluded",
            "percentile": "nearest-rank on the sorted sample: sorted[ceil(p/100*n)-1], no "
            "interpolation, so each published percentile is an observed request",
            "throughput_rps": "successful requests / wall seconds for the configuration",
            "equivalence_rate": "share of requests whose chunk_id SET equals the serial baseline "
            "for that question; this is the invalidation criterion",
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
        "metrics": metrics,
        "configs": configs,
        "validity": {
            "criterion": "zero errors and set-equivalence >= tolerance against the serial "
            "baseline (D29 amendment); order equivalence is reported, never enforced",
            "requests_compared": len(ok_rows),
            "errors": errors,
            "differing_set": len(differing),
            "set_equivalence_rate": set_rate,
            "order_equivalence_rate": order_rate,
            "tolerance": SET_EQUIVALENCE_TOLERANCE,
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
