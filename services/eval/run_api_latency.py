"""API-path retrieval latency with and without the connection pool (D31).

`services/eval/run_latency.py` measures `retrieve()` in-process. This harness talks to a real
uvicorn process over HTTP, so it measures the path `/ask` actually serves: request parsing, the
pool checkout (or the old per-request connect), retrieval and response serialisation. Generation
is disabled by starting the server with an empty `GEMINI_API_KEY`, so every request is retrieval
only and no quota is spent.

Two arms, same code, same HTTP layer:

  pool     -- `CLAUSELENS_DB_POOL=1`, one `psycopg_pool.ConnectionPool` per server process;
  no_pool  -- `CLAUSELENS_DB_POOL=0`, the pre-D31 `db.connect()` per request.

The within-run `pool` vs `no_pool` difference is the causal estimate. D30's in-process
`reused`/`per_request` arms are cited as the reference shape, not as a like-for-like speedup.

Usage:
    uv run python -m services.eval.run_api_latency
    uv run python -m services.eval.run_api_latency --workers 1,4 --reps 2 --tag api-latency40
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import math
import os
import platform
import queue
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.core import settings
from services.api.app import POOL_MAX, POOL_MIN, POOL_TIMEOUT
from services.eval.run_eval import MANIFEST_PATH, REPO, RUNS_DIR, load_gold

ARMS = ("pool", "no_pool")
DEFAULT_WORKERS = "1,2,4,8"
WARMUP_REQUESTS = 5
MAX_DIFFERING_SHARE = 0.01
POOL_ENV = "CLAUSELENS_DB_POOL"
D30_PATH = REPO / "docs" / "runs" / "20261201T133352Z-latency40.json"


# --- the rule, and the evidence it is read from -------------------------------------------------


def _sha(chunk_ids: list[str]) -> str:
    return hashlib.sha256(",".join(chunk_ids).encode("utf-8")).hexdigest()


def _equivalence(rows: list[dict[str, Any]]) -> dict[str, Any]:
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
    if counts["errors"] or not counts["ok"]:
        return False
    return (counts["ok"] - counts["differing_set"]) / counts["ok"] >= 1 - MAX_DIFFERING_SHARE


def _percentiles(values: list[float], prefix: str) -> dict[str, float | None]:
    if not values:
        return {f"{prefix}_p50": None, f"{prefix}_p95": None, f"{prefix}_p99": None, f"{prefix}_max": None}
    ordered = sorted(values)

    def at(percent: int) -> float:
        return round(ordered[max(0, math.ceil(percent / 100 * len(ordered)) - 1)], 1)

    return {
        f"{prefix}_p50": at(50),
        f"{prefix}_p95": at(95),
        f"{prefix}_p99": at(99),
        f"{prefix}_max": round(ordered[-1], 1),
    }


# --- server lifecycle --------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _start_server(arm: str) -> tuple[subprocess.Popen[Any], str, Any]:
    port = _free_port()
    env = {**os.environ, POOL_ENV: "1" if arm == "pool" else "0", "GEMINI_API_KEY": ""}
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = RUNS_DIR / f"api-latency-{arm}.log"
    log = log_path.open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "services.api.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=REPO,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 180
    while time.time() < deadline:
        if proc.poll() is not None:
            log.close()
            print(log_path.read_text(encoding="utf-8")[-3000:], file=sys.stderr)
            raise SystemExit(f"server for {arm} exited before readiness; see {log_path}")
        try:
            with urllib.request.urlopen(f"{base}/health", timeout=3) as resp:
                if resp.status == 200:
                    return proc, base, log
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(1)
    proc.terminate()
    log.close()
    raise SystemExit(f"server for {arm} not ready in 180 s; see {log_path}")


def _stop_server(proc: subprocess.Popen[Any], log: Any) -> None:
    try:
        proc.terminate()
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)
    finally:
        log.close()


# --- the client --------------------------------------------------------------------------------


class _Client:
    """One keep-alive HTTP connection per worker, so the variable is the server's DB connection."""

    def __init__(self, base: str):
        host, port = base.removeprefix("http://").rsplit(":", 1)
        self.host = host
        self.port = int(port)
        self.conn: http.client.HTTPConnection | None = None

    def _connect(self) -> None:
        self.conn = http.client.HTTPConnection(self.host, self.port, timeout=180)

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.conn is None:
            self._connect()
        assert self.conn is not None
        body = json.dumps(payload).encode("utf-8")
        self.conn.request(
            "POST", "/ask", body=body, headers={"Content-Type": "application/json"}
        )
        response = self.conn.getresponse()
        raw = response.read()
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}: {raw[:300]!r}")
        return json.loads(raw)

    def post(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return self._post(payload)
        except (http.client.HTTPException, OSError):
            self.close()
            self._connect()
            return self._post(payload)

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None


def _serial_baseline(base: str, items: list[dict[str, Any]], k: int) -> dict[str, list[str]]:
    client = _Client(base)
    try:
        baseline: dict[str, list[str]] = {}
        for item in items:
            body = client.post({"question": item["question"], "k": k})
            baseline[item["item_id"]] = [citation["chunk_id"] for citation in body["citations"]]
        return baseline
    finally:
        client.close()


def _warm_up(base: str, items: list[dict[str, Any]], k: int) -> None:
    client = _Client(base)
    try:
        for item in items[:WARMUP_REQUESTS]:
            client.post({"question": item["question"], "k": k})
    finally:
        client.close()


def _run_config(
    arm: str,
    base: str,
    workers: int,
    items: list[dict[str, Any]],
    k: int,
    baseline: dict[str, list[str]],
    reps: int,
) -> tuple[list[dict[str, Any]], float]:
    tasks: queue.Queue[tuple[int, dict[str, Any]]] = queue.Queue()
    for rep in range(reps):
        for item in items:
            tasks.put((rep, item))
    rows: list[dict[str, Any]] = []
    lock = threading.Lock()

    def worker() -> None:
        client = _Client(base)
        try:
            while True:
                try:
                    rep, item = tasks.get_nowait()
                except queue.Empty:
                    return
                baseline_ids = baseline[item["item_id"]]
                started = time.perf_counter()
                ids: list[str] = []
                server_ms: int | None = None
                error: str | None = None
                try:
                    body = client.post({"question": item["question"], "k": k})
                    server_ms = body.get("retrieval_ms")
                    ids = [citation["chunk_id"] for citation in body.get("citations", [])]
                except Exception as exc:  # noqa: BLE001 - a failed request is data
                    error = f"{type(exc).__name__}: {exc}"
                http_ms = (time.perf_counter() - started) * 1000
                with lock:
                    rows.append(
                        {
                            "arm": arm,
                            "workers": workers,
                            "rep": rep,
                            "item_id": item["item_id"],
                            "http_ms": round(http_ms, 1),
                            "server_retrieval_ms": server_ms,
                            "ok": error is None,
                            "identical_to_serial_set": (
                                set(ids) == set(baseline_ids) if not error else None
                            ),
                            "identical_to_serial_order": (
                                ids == baseline_ids if not error else None
                            ),
                            "chunk_ids_hash": _sha(ids) if not error else None,
                            "baseline_chunk_ids_hash": _sha(baseline_ids),
                            **({"error": error} if error else {}),
                        }
                    )
        finally:
            client.close()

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
    counts = _equivalence(rows)
    http_ms = [row["http_ms"] for row in rows if row["ok"]]
    server_ms = [
        float(row["server_retrieval_ms"])
        for row in rows
        if row["ok"] and row["server_retrieval_ms"] is not None
    ]
    return {
        "arm": arm,
        "workers": workers,
        "requests": counts["requests"],
        "ok": counts["ok"],
        "errors": counts["errors"],
        **_percentiles(http_ms, "http_ms"),
        **_percentiles(server_ms, "retrieval_ms"),
        "throughput_rps": round(counts["ok"] / wall_seconds, 2) if wall_seconds > 0 else None,
        "wall_seconds": round(wall_seconds, 1),
        "differing_set": counts["differing_set"],
        "set_equivalence_rate": counts["set_equivalence_rate"],
        "order_equivalence_rate": counts["order_equivalence_rate"],
    }


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    return round(numerator / denominator, 2) if numerator and denominator else None


def _comparison(configs: list[dict[str, Any]], workers: list[int]) -> dict[str, Any]:
    d30 = json.loads(D30_PATH.read_text(encoding="utf-8"))
    reference = {(row["arm"], row["workers"]): row for row in d30["configs"]}
    by_arm = {
        arm: {row["workers"]: row for row in configs if row["arm"] == arm} for arm in ARMS
    }
    readings: dict[str, Any] = {"d30_run": D30_PATH.name}
    for count in workers:
        pool = by_arm["pool"].get(count)
        no_pool = by_arm["no_pool"].get(count)
        if pool and no_pool:
            readings[f"pool_over_no_pool@w{count}"] = {
                "http_p50": pool["http_ms_p50"],
                "no_pool_http_p50": no_pool["http_ms_p50"],
                "http_ratio": _ratio(pool["http_ms_p50"], no_pool["http_ms_p50"]),
                "retrieval_p50": pool["retrieval_ms_p50"],
                "no_pool_retrieval_p50": no_pool["retrieval_ms_p50"],
                "retrieval_ratio": _ratio(
                    pool["retrieval_ms_p50"], no_pool["retrieval_ms_p50"]
                ),
            }
        for arm, ref_arm in (("pool", "reused"), ("no_pool", "per_request")):
            candidate = by_arm[arm].get(count)
            reference_row = reference.get((ref_arm, count))
            if candidate and reference_row:
                readings[f"{arm}@w{count}_vs_d30_{ref_arm}"] = {
                    "api_http_p50": candidate["http_ms_p50"],
                    "api_retrieval_p50": candidate["retrieval_ms_p50"],
                    "d30_p50": reference_row["latency_ms_p50"],
                    "http_ratio": _ratio(
                        candidate["http_ms_p50"], reference_row["latency_ms_p50"]
                    ),
                }
    return readings


# --- entry point -------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workers", default=DEFAULT_WORKERS, metavar="LIST")
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--k", type=int, default=40)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--tag", default="api-latency40")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    worker_counts = sorted({int(value) for value in args.workers.split(",") if value.strip()})
    if not worker_counts or min(worker_counts) < 1:
        raise SystemExit("--workers must list positive integers")
    if args.reps < 1:
        raise SystemExit("--reps must be at least 1")

    items = load_gold(args.limit)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    print(
        f"api latency | {len(items)} questions x {args.reps} reps | workers {worker_counts} | "
        f"k={args.k} | pool {POOL_MIN}-{POOL_MAX}"
    )

    configs: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    started = time.perf_counter()
    for arm in ARMS:
        proc, base, log = _start_server(arm)
        try:
            print(f"{arm}: server ready at {base}")
            baseline = _serial_baseline(base, items, args.k)
            _warm_up(base, items, args.k)
            for count in worker_counts:
                arm_rows, wall = _run_config(
                    arm, base, count, items, args.k, baseline, args.reps
                )
                rows.extend(arm_rows)
                config = summarise_config(arm_rows, wall, arm, count)
                configs.append(config)
                print(
                    f"  {arm:<7} W={count}: http p50 {config['http_ms_p50']} ms, "
                    f"p95 {config['http_ms_p95']} ms, server p50 {config['retrieval_ms_p50']} ms, "
                    f"{config['throughput_rps']} req/s, {config['errors']} error(s), "
                    f"{config['differing_set']} differing set(s)"
                )
        finally:
            _stop_server(proc, log)
    seconds = time.perf_counter() - started

    validity: dict[str, Any] = {}
    for arm in (*ARMS, "all"):
        counts = _equivalence(rows if arm == "all" else [row for row in rows if row["arm"] == arm])
        validity[arm] = {
            "requests_compared": counts["ok"],
            "errors": counts["errors"],
            "differing_set": counts["differing_set"],
            "set_equivalence_rate": counts["set_equivalence_rate"],
            "order_equivalence_rate": counts["order_equivalence_rate"],
            "valid": _is_valid(counts),
        }
    for row in _equivalence(rows)["differing"]:
        print(
            f"  differing set: {row['arm']} W={row['workers']} rep {row['rep']} "
            f"{row['item_id']}: hash {(row['chunk_ids_hash'] or '')[:12]}"
            f" vs baseline {(row['baseline_chunk_ids_hash'] or '')[:12]}"
        )

    run = {
        "tag": args.tag,
        "mode": "api_latency",
        "context": "HTTP POST /ask, retrieval only; generation disabled (GEMINI_API_KEY empty)",
        "ran_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "k": args.k,
        "embed_model": settings.embed_model(),
        "retriever": "hybrid",
        "chunk_table": "chunks_clause",
        "reps": args.reps,
        "workers": worker_counts,
        "endpoint": {
            "method": "POST",
            "path": "/ask",
            "payload": '{"question": <gold question>, "k": 40}',
            "server": "uvicorn, one worker, 127.0.0.1",
        },
        "arms": {
            "pool": "CLAUSELENS_DB_POOL=1: one psycopg_pool.ConnectionPool per server process",
            "no_pool": "CLAUSELENS_DB_POOL=0: db.connect() per request, the pre-D31 path",
        },
        "pool": {
            "min_size": POOL_MIN,
            "max_size": POOL_MAX,
            "timeout_s": POOL_TIMEOUT,
            "autocommit": True,
        },
        "metric_definitions": {
            "http_ms": "client wall clock around the HTTP request through the full response body",
            "retrieval_ms": "server-reported `/ask` retrieval time (the handler's own timer)",
            "percentile": "nearest-rank on the sorted sample: sorted[ceil(p/100*n)-1]",
            "throughput_rps": "successful requests / wall seconds for the configuration",
            "set_equivalence_rate": "share of requests whose chunk_id SET equals that arm's "
            "serial baseline; the invalidation criterion (D29 amendment)",
            "order_equivalence_rate": "share whose chunk_id SEQUENCE equals the baseline; "
            "reported, never enforced",
        },
        "protocol": {
            "questions": len(items),
            "requests_per_config": len(items) * args.reps,
            "warmup_requests_discarded_per_arm": WARMUP_REQUESTS,
            "serial_baseline": "one pass over the questions on one HTTP connection per arm, "
            "not sampled",
            "generation": "disabled: server started with GEMINI_API_KEY empty; /ask returns "
            "citations with answer_error",
        },
        "hardware": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
            "note": "single host, CPU-only embedder, Neon free tier over the public internet; "
            "real uvicorn on loopback, one worker",
        },
        "gold": {
            "path": manifest["gold"]["path"],
            "count": len(items),
            "sha256": manifest["gold"]["sha256"],
            "built_at_utc": manifest["gold"].get("built_at_utc"),
        },
        "readings": _comparison(configs, worker_counts),
        "configs": configs,
        "validity": validity,
        "wall_seconds": round(seconds, 1),
        "unmeasured": [
            "generation latency (no generation in this measurement)",
            "multi-worker uvicorn deployment (one worker process)",
            "other depths and other corpora (only the adopted k=40 clause default)",
            "client-side TCP setup beyond the first request (one keep-alive connection per worker)",
        ],
        "items": rows,
    }

    print(f"\ntotal wall {run['wall_seconds']} s | {len(rows)} requests")
    for arm, block in validity.items():
        print(
            f"  {arm:<7}: {block['errors']} error(s), {block['differing_set']}/"
            f"{block['requests_compared']} differing set(s), valid={block['valid']}"
        )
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
