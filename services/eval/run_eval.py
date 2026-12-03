"""Eval runner with two separately-reported modes (D16), sharing the API's code path (D4).

`--mode retrieval` (default) asks the real question of the real retriever, then generates from
the top-k chunks. That number is the product number, and it is capped by retrieval.

`--mode oracle` skips retrieval entirely and hands the model **every chunk on the gold page**.
It measures the generation step alone: if answer accuracy is low here, the prompt/answer path is
at fault; if it is high here and low in retrieval mode, retrieval is. Retrieval metrics are not
computed in this mode -- they would be 1.0 by construction and mean nothing.

Answers are cached on (model, prompt version, system instruction, exact prompt text), so
rerunning a report, a metric or a crashed run does not spend the free tier's 20 requests/day
(D16). Only successes are cached, and any cache read/write failure is recorded rather than
swallowed.

A run is written to `services/eval/runs/<timestamp>-<tag>.json` with model, prompt version, mode,
k, gold-set hash, per-item ranks, citations, answers, answer checks and cache counts. Numbers in
`docs/results.md` are copied from a run file, never typed from memory.

The gold set is frozen: the runner refuses to run when `datasets/gold-extractive.jsonl` does not
match the sha256 recorded in `datasets/manifest.json` (D8).

Usage:
    uv run python -m services.eval.run_eval                          # retrieval + answers
    uv run python -m services.eval.run_eval --mode oracle            # generation only
    uv run python -m services.eval.run_eval --limit 10 --tag fast
    uv run python -m services.eval.run_eval --no-generate            # retrieval only, no API calls
    uv run python -m services.eval.run_eval --no-cache               # ignore cached answers
    uv run python -m services.eval.run_eval --stub-answer '{"answer":"x","citations":[1]}'
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from packages.core import db, settings
from packages.core.generate import (
    PROMPT_VERSION,
    SYSTEM,
    Answer,
    build_prompt,
    generate_answer,
)
from packages.core.models import get_model
from packages.core.models.base import MissingKeyError, ModelError
from packages.core.models.stub import StubModel
from packages.core.retrieve import (
    DEFAULT_CHUNK_TABLE,
    DEFAULT_K,
    RERANK_MODEL,
    RERANK_POOL,
    identify_contracts,
    retrieve,
    retrieve_floor_then_pool,
    retrieve_quota,
    retrieve_reranked,
)
from services.eval import cache as answer_cache
from services.eval.metrics import (
    DEFAULT_KS,
    GRADED_HIT_THRESHOLD,
    METRIC_DEFINITIONS,
    answer_contains_expected,
    answer_span_f1,
    doc_rank,
    page_rank,
    run_wilson_intervals,
    span_coverage,
    span_rank,
    summarise,
    summarise_answers,
    summarise_baseline,
    summarise_spans,
)

REPO = Path(__file__).resolve().parents[2]
MANIFEST_PATH = REPO / "datasets" / "manifest.json"
GOLD_PATH = REPO / "datasets" / "gold-extractive.jsonl"
RUNS_DIR = REPO / "services" / "eval" / "runs"
MODES = ("retrieval", "oracle")
ITEM_FIELDS = ("item_id", "clause", "question", "doc_id", "expected_page")


def load_gold(limit: int = 0) -> list[dict[str, Any]]:
    """Read the frozen gold set, refusing to run if its hash drifted from the manifest."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    expected = manifest.get("gold", {}).get("sha256")
    if not expected:
        raise SystemExit("datasets/manifest.json has no gold entry; build it: make gold")
    actual = hashlib.sha256(GOLD_PATH.read_bytes()).hexdigest()
    if actual != expected:
        raise SystemExit(
            f"gold set changed since it was frozen (manifest {expected[:12]}..., file "
            f"{actual[:12]}...). The eval set must not be edited after the first measured "
            "run (D8): rebuild deliberately with `make gold` and re-run every number."
        )
    items = [json.loads(line) for line in GOLD_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    return items[:limit] if limit else items


def _hits_json(hits: list[dict[str, Any]], with_score: bool) -> list[dict[str, Any]]:
    """The citations a run file keeps: rank + address, plus the score retrieval produced.

    A reranked hit keeps the RRF `score` it arrived with and adds `rerank_score`, so the two
    orderings are both visible in the run file instead of one overwriting the other (D25).
    """
    return [
        {
            "rank": rank,
            "chunk_id": hit["chunk_id"],
            "doc_id": hit["doc_id"],
            "page": hit["page"],
            "tokens": hit.get("token_count"),
            **({"score": round(hit["score"], 4)} if with_score else {}),
            **(
                {"rerank_score": round(hit["rerank_score"], 4)}
                if hit.get("rerank_score") is not None
                else {}
            ),
        }
        for rank, hit in enumerate(hits, start=1)
    ]


def _question(item: dict[str, Any], name_contract: bool, doc_titles: dict[str, str]) -> str:
    """Optionally rewrite the question to name the contract (identification ablation)."""
    if not name_contract:
        return item["question"]
    title = doc_titles.get(item["doc_id"], item["doc_id"])
    return f"In {title}: {item['question']}"


def _context(
    item: dict[str, Any],
    conn: Any,
    mode: str,
    k: int,
    started: float,
    retriever: str = "hybrid",
    scope: str = "unscoped",
    name_contract: bool = False,
    doc_titles: dict[str, str] | None = None,
    candidate_docs: int | None = None,
    candidate_quota: int | None = None,
    candidate_floor: bool = False,
    rerank: bool = False,
    pool: int | None = None,
    chunk_table: str = "chunks",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The chunks this item's mode feeds the model, plus the mode's timing/rank fields."""
    doc_titles = doc_titles or {}
    question = _question(item, name_contract, doc_titles)
    if mode == "oracle":
        hits = db.page_chunks(conn, item["doc_id"], item["expected_page"])
        return hits, {
            "context_ms": round((time.perf_counter() - started) * 1000),
            "context_chunks": len(hits),
            "question_asked": question,
        }
    doc_id = item["doc_id"] if scope == "scoped" else None
    stage1_rank: int | None = None
    if candidate_docs is not None and doc_id is None:
        # Stage one ranks contracts; record where the gold contract landed so the run file can
        # separate "stage one dropped the contract" from "stage two ranked its page badly" (D21).
        candidates = identify_contracts(
            question, conn=conn, limit=candidate_docs, table=chunk_table,
        )
        stage1_rank = next(
            (rank for rank, candidate in enumerate(candidates, start=1) if candidate == item["doc_id"]),
            None,
        )
        doc_id = candidates or None
        if not doc_id:
            return [], {
                "page_rank": None,
                "doc_rank": None,
                "span_rank": None,
                "span_coverage": 0.0,
                "retrieval_ms": round((time.perf_counter() - started) * 1000),
                "question_asked": question,
                "scope": scope,
                "stage1_rank": stage1_rank,
            }
    if rerank:
        # One retrieval, two orderings (D25): the reordered list and the pool it came from. The
        # pool is recorded with its own ranks so the baseline arm cannot drift from this run.
        reranked, pool, rerank_ms = retrieve_reranked(
            question, k=k, conn=conn, retriever=retriever, doc_id=doc_id, table=chunk_table
        )
        return reranked, {
            "page_rank": page_rank(reranked, item["doc_id"], item["expected_page"]),
            "doc_rank": doc_rank(reranked, item["doc_id"]),
            "span_rank": span_rank(reranked, item["expected_text"]),
            "span_coverage": span_coverage(reranked, item["expected_text"]),
            "baseline_page_rank": page_rank(pool, item["doc_id"], item["expected_page"]),
            "baseline_doc_rank": doc_rank(pool, item["doc_id"]),
            "pool_size": len(pool),
            "rerank_ms": rerank_ms,
            "retrieval_ms": round((time.perf_counter() - started) * 1000),
            "question_asked": question,
            "scope": scope,
            **({"stage1_rank": stage1_rank} if candidate_docs is not None else {}),
        }
    if candidate_floor and isinstance(doc_id, list):
        # D39: one chunk per candidate contract, then the rest from the pooled ranking.
        hits = retrieve_floor_then_pool(
            question,
            doc_id,
            k=k,
            conn=conn,
            retriever=retriever,
            table=chunk_table,
            pool=pool,
        )
    elif candidate_quota is not None and isinstance(doc_id, list):
        # D38: stage two takes at most `candidate_quota` chunks from each candidate contract and
        # fills the k slots round-robin, instead of ranking one pooled list across contracts.
        hits = retrieve_quota(
            question,
            doc_id,
            candidate_quota,
            k=k,
            conn=conn,
            retriever=retriever,
            table=chunk_table,
            pool=pool,
        )
    else:
        hits = retrieve(
            question, k=k, conn=conn, retriever=retriever, doc_id=doc_id, pool=pool, table=chunk_table
        )
    return hits, {
        "page_rank": page_rank(hits, item["doc_id"], item["expected_page"]),
        "doc_rank": doc_rank(hits, item["doc_id"]),
        "span_rank": span_rank(hits, item["expected_text"]),
        "span_coverage": span_coverage(hits, item["expected_text"]),
        "retrieval_ms": round((time.perf_counter() - started) * 1000),
        "question_asked": question,
        "scope": "candidates" if candidate_docs is not None and scope == "unscoped" else scope,
        **({"stage1_rank": stage1_rank} if candidate_docs is not None else {}),
    }


def _apply_answer(
    row: dict[str, Any], answer: Answer, item: dict[str, Any], hits: list[dict[str, Any]]
) -> None:
    """Record an answer (fresh or cached) and the two correctness checks against the gold item."""
    cited = [hits[rank - 1] for rank in answer.cited_ranks if 0 < rank <= len(hits)]
    span_f1 = answer_span_f1(answer.text, item["expected_text"])
    row.update(
        {
            "answer": answer.text,
            "answer_span_f1": span_f1,
            "answer_span_hit": span_f1 >= GRADED_HIT_THRESHOLD,
            "answer_model": answer.model,
            "prompt_version": answer.prompt_version,
            "cited_ranks": answer.cited_ranks,
            "grounded": answer.grounded,
            "generation_ms": answer.latency_ms,
            "input_tokens": answer.input_tokens,
            "output_tokens": answer.output_tokens,
            "answer_contains_expected": answer_contains_expected(
                answer.text, item["expected_text"]
            ),
            "cited_expected_page": any(
                hit["doc_id"] == item["doc_id"] and hit["page"] == item["expected_page"]
                for hit in cited
            ),
        }
    )


def evaluate(
    items: list[dict[str, Any]],
    k: int,
    model: Any | None,
    generate: bool,
    mode: str,
    use_cache: bool = True,
    cache_root: Path | None = None,
    retriever: str = "hybrid",
    scope: str = "unscoped",
    name_contract: bool = False,
    doc_titles: dict[str, str] | None = None,
    candidate_docs: int | None = None,
    candidate_quota: int | None = None,
    candidate_floor: bool = False,
    rerank: bool = False,
    pool: int | None = None,
    chunk_table: str = "chunks",
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Retrieve (or fetch the gold page), then optionally answer, once per gold item."""
    rows: list[dict[str, Any]] = []
    counts = {"hits": 0, "misses": 0, "load_errors": 0, "write_errors": 0, "db_reconnects": 0}
    conn = db.connect()
    try:
        for item in items:
            started = time.perf_counter()
            # A generation run sits idle for minutes between items, so a pooled connection
            # can be closed underneath it (observed 2026-11-29: "SSL connection has been
            # closed unexpectedly" at item 9 of an oracle run, which killed the whole run
            # and the run file with it). Re-read the item's context after one reconnect:
            # it is a cheap read, and the answers already paid for are kept.
            try:
                hits, fields = _context(
                    item,
                    conn,
                    mode,
                    k,
                    started,
                    retriever=retriever,
                    scope=scope,
                    name_contract=name_contract,
                    doc_titles=doc_titles,
                    candidate_docs=candidate_docs,
                    candidate_quota=candidate_quota,
                    candidate_floor=candidate_floor,
                    rerank=rerank,
                    pool=pool,
                    chunk_table=chunk_table,
                )
            except psycopg.OperationalError:
                counts["db_reconnects"] += 1
                with contextlib.suppress(psycopg.Error):
                    # Closing a dropped connection can itself raise; it is already gone.
                    conn.close()
                conn = db.connect()
                try:
                    hits, fields = _context(
                        item,
                        conn,
                        mode,
                        k,
                        started,
                        retriever=retriever,
                        scope=scope,
                        name_contract=name_contract,
                        doc_titles=doc_titles,
                        candidate_docs=candidate_docs,
                        candidate_quota=candidate_quota,
                        candidate_floor=candidate_floor,
                        rerank=rerank,
                        pool=pool,
                        chunk_table=chunk_table,
                    )
                except psycopg.OperationalError as exc:
                    # Still down: record the item as un-contexted and keep the run alive rather
                    # than discarding every answer already generated.
                    rows.append(
                        {
                            **{field: item[field] for field in ITEM_FIELDS},
                            "hits": [],
                            "context_error": f"db connection lost after one reconnect: {exc}",
                        }
                    )
                    continue
            row: dict[str, Any] = {
                **{field: item[field] for field in ITEM_FIELDS},
                **fields,
                "hits": _hits_json(hits, with_score=mode == "retrieval"),
            }
            if not hits:
                row["context_error"] = f"{mode} context returned no chunks"
                rows.append(row)
                continue

            if generate and model is not None:
                prompt = build_prompt(item["question"], hits)
                key = answer_cache.answer_cache_key(prompt, model.name, PROMPT_VERSION, SYSTEM)
                answer = None
                if use_cache:
                    try:
                        payload = answer_cache.load(key, cache_root)
                        answer = Answer.from_payload(payload) if payload else None
                    except (answer_cache.CacheError, ValueError) as exc:
                        # A broken entry is not a miss: say so, then re-buy it once.
                        counts["load_errors"] += 1
                        row["cache_load_error"] = str(exc)

                if answer is not None:
                    counts["hits"] += 1
                    row["cached"] = True
                else:
                    # A miss is "not cached", whether or not the call then succeeded, so a
                    # quota-blocked run reports the attempts it made.
                    counts["misses"] += 1
                    row["cached"] = False
                    try:
                        answer = generate_answer(item["question"], hits, model=model, prompt=prompt)
                    except (MissingKeyError, ModelError) as exc:
                        # Not cached: a quota/outage is a "try again", not a fact about the item.
                        row["answer"] = None
                        row["generation_error"] = str(exc)
                    else:
                        if use_cache:
                            try:
                                answer_cache.store(key, answer.to_payload(), cache_root)
                            except answer_cache.CacheError as exc:
                                # Keep the answer (already paid for) but never hide the lost write.
                                counts["write_errors"] += 1
                                row["cache_write_error"] = str(exc)
                if answer is not None:
                    _apply_answer(row, answer, item, hits)

            rows.append(row)
    finally:
        conn.close()
    return rows, counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=MODES, default="retrieval", help="context to generate from")
    parser.add_argument("--limit", type=int, default=0, help="score only the first N gold items")
    parser.add_argument("--k", type=int, default=DEFAULT_K, help="chunks retrieved per question")
    parser.add_argument("--tag", default=None, help="label in the run filename (default: the mode)")
    parser.add_argument("--no-generate", action="store_true", help="retrieval only; no API calls")
    parser.add_argument(
        "--retriever",
        choices=("dense", "lexical", "hybrid"),
        default="hybrid",
        help="retrieval signal for --mode retrieval (default: hybrid, D19)",
    )
    parser.add_argument(
        "--scope",
        choices=("unscoped", "scoped"),
        default="unscoped",
        help="retrieval scope: unscoped searches the whole corpus; scoped restricts to the gold contract",
    )
    parser.add_argument(
        "--name-contract",
        action="store_true",
        help="rewrite questions to name the contract (identification ablation)",
    )
    parser.add_argument(
        "--candidate-docs",
        type=int,
        default=None,
        metavar="N",
        help="two-stage retrieval: rank contracts first, then chunks inside the top N (D21)",
    )
    parser.add_argument(
        "--candidate-quota",
        type=int,
        default=None,
        metavar="Q",
        help="two-stage only: take at most Q chunks from each candidate contract and fill k slots "
        "round-robin instead of ranking one pooled list (D38); requires --candidate-docs",
    )
    parser.add_argument(
        "--candidate-floor",
        action="store_true",
        help="two-stage only: one chunk per candidate contract first, then fill the rest from the "
        "pooled ranking across candidates (D39); requires --candidate-docs",
    )
    parser.add_argument(
        "--chunk-table",
        default=DEFAULT_CHUNK_TABLE,
        choices=("chunks", "chunks_clause", "chunks_clause_ov120"),
        help="chunk corpus to retrieve from (default chunks_clause, the adopted clause-level index, "
        "D27; pass chunks for the page-window corpus every pre-D27 number was measured on, or "
        "chunks_clause_ov120 for the 120-token-overlap sweep, D36)",
    )
    parser.add_argument(
        "--pool-depth",
        type=int,
        default=None,
        metavar="N",
        help="hybrid runs: pull N candidates per signal before RRF fusion (default max(k, 50)); "
        "fixing it above k holds the ordering constant while k moves, for a depth curve (D26)",
    )
    parser.add_argument(
        "--ks",
        default=None,
        metavar="LIST",
        help="comma-separated cut points to score, all <= k (e.g. 8,20,30,40,50,60); "
        "defaults to the standard sets below",
    )
    parser.add_argument(
        "--rerank",
        action="store_true",
        help="reorder the hybrid candidate pool with a cross-encoder before truncating (D25); "
        "records the un-reranked order of the same pool as the baseline arm",
    )
    parser.add_argument("--no-cache", action="store_true", help="ignore cached answers, always call the model")
    parser.add_argument(
        "--cache-dir",
        default=None,
        metavar="PATH",
        help="answer cache directory (default: services/eval/cache/answers); lets cache-hit and "
        "cache-failure behaviour be exercised without touching the real cache",
    )
    parser.add_argument(
        "--stub-answer",
        default=None,
        metavar="JSON",
        help="stub model that always replies with this JSON (e.g. '{\"answer\":\"x\",\"citations\":[1]}'); "
        "no API call, no key, no quota -- for verifying the harness",
    )
    parser.add_argument("--dry-run", action="store_true", help="print metrics, write no run file")
    args = parser.parse_args(argv)

    if args.candidate_quota is not None:
        if args.candidate_docs is None:
            parser.error("--candidate-quota needs --candidate-docs: it fills the stage-one candidates")
        if args.rerank:
            parser.error("--candidate-quota and --rerank are two stage-two orderings; pick one")
        if args.candidate_quota <= 0:
            parser.error("--candidate-quota must be positive")
    if args.candidate_floor:
        if args.candidate_docs is None:
            parser.error("--candidate-floor needs --candidate-docs: there is no contract to floor")
        if args.candidate_quota is not None:
            parser.error("--candidate-floor already fixes one chunk per contract; drop --candidate-quota")
        if args.rerank:
            parser.error("--candidate-floor and --rerank are two stage-two orderings; pick one")

    if args.mode == "oracle" and args.no_generate:
        raise SystemExit(
            "--mode oracle exists to measure generation, so it cannot be combined with "
            "--no-generate; drop --no-generate (or use --mode retrieval)"
        )
    if args.mode == "oracle" and args.rerank:
        raise SystemExit("--rerank reorders retrieved candidates, so it cannot be used with --mode oracle")

    tag = args.tag or args.mode
    items = load_gold(args.limit)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    if args.stub_answer:
        model: Any | None = StubModel(args.stub_answer)
        print(f"stub model '{model.name}': fixed reply, no API call, no quota spent")
    elif args.no_generate:
        model = None
        print("--no-generate: running retrieval only, answer checks will be unmeasured.")
    else:
        model = get_model()
        if model is not None and hasattr(model, "max_attempts"):
            # The free tier counts requests, not tokens: a retry spends another item's slot in
            # the 20/day allowance (measured 2026-11-30, D28). An eval run gets one per item.
            model.max_attempts = 1
        if model is None:
            print("GEMINI_API_KEY is empty: running retrieval only, answer checks will be unmeasured.")

    cache_root = Path(args.cache_dir) if args.cache_dir else None
    started = time.perf_counter()
    doc_titles = {doc["doc_id"]: doc.get("original_name", doc["doc_id"]) for doc in manifest.get("documents", [])}
    rows, counts = evaluate(
        items,
        args.k,
        model,
        generate=not args.no_generate,
        mode=args.mode,
        use_cache=not args.no_cache,
        cache_root=cache_root,
        retriever=args.retriever,
        scope=args.scope,
        name_contract=args.name_contract,
        doc_titles=doc_titles,
        candidate_docs=args.candidate_docs,
        candidate_quota=args.candidate_quota,
        candidate_floor=args.candidate_floor,
        rerank=args.rerank,
        pool=args.pool_depth,
        chunk_table=args.chunk_table,
    )
    seconds = time.perf_counter() - started

    # A reranked run reports the product point (8) and the deeper cut in one file: reordering the
    # whole pool is global, so k=8 is the same ordering truncated (D25). An explicit --ks does the
    # same for a depth curve, where every cut is a prefix of one fused ordering (D26).
    if args.ks:
        ks = tuple(sorted(int(value) for value in args.ks.split(",") if value.strip()))
        if max(ks) > args.k:
            raise SystemExit(f"--ks asks for {max(ks)} but --k is {args.k}; k must cover every cut")
    elif args.rerank:
        ks = tuple(sorted({*DEFAULT_KS, args.k}))
    else:
        ks = (1, 3, args.k) if args.k not in DEFAULT_KS else DEFAULT_KS
    if args.mode == "retrieval":
        metrics = summarise(rows, ks=ks)
        metrics.update(summarise_spans(rows, ks=ks))
        answer_note = (
            "answer rates are capped by retrieval recall; --mode oracle isolates generation"
        )
    else:
        metrics = {"items": len(rows)}
        answer_note = (
            "retrieval metrics not computed: oracle mode hands the model the gold page, so "
            "recall/MRR would be 1.0 by construction"
        )
    if args.pool_depth is not None:
        # The curve's ceiling, and the price of each cut point: passage tokens the model would read.
        metrics[f"pool_page_recall@{args.pool_depth}"] = round(
            sum(1 for row in rows if row.get("page_rank") is not None) / len(rows), 4
        )
        for cut in ks:
            totals = sorted(
                sum(hit.get("tokens") or 0 for hit in (row.get("hits") or [])[:cut])
                for row in rows
                if row.get("hits")
            )
            if totals:
                metrics[f"context_tokens@{cut}"] = totals[len(totals) // 2]
    if args.rerank:
        metrics.update(summarise_baseline(rows, ks=ks))
        metrics[f"pool_page_recall@{RERANK_POOL}"] = round(
            sum(1 for row in rows if row.get("page_rank") is not None) / len(rows), 4
        )
        rerank_ms = sorted(row["rerank_ms"] for row in rows if row.get("rerank_ms") is not None)
        metrics["rerank_ms_median"] = rerank_ms[len(rerank_ms) // 2] if rerank_ms else None
    metrics.update(summarise_answers(rows))

    # Run-level totals are pure aggregation of the per-item fields, but the cost log quotes
    # totals and a run file should not have to be re-added by hand to be auditable.
    answered_rows = [row for row in rows if row.get("answer")]
    gen_ms = sorted(
        row["generation_ms"] for row in answered_rows if row.get("generation_ms") is not None
    )
    token_totals = {
        "input": sum(row.get("input_tokens") or 0 for row in answered_rows),
        "output": sum(row.get("output_tokens") or 0 for row in answered_rows),
        "items": len(answered_rows),
        "note": (
            "provider-reported usage summed over this run's answers; a cached answer reuses the "
            "counts from the call that produced it, so a rerun adds no tokens"
        ),
    }

    unmeasured = ["latency percentiles under load"]
    if model is None:
        reason = "--no-generate" if args.no_generate else "GEMINI_API_KEY empty"
        unmeasured.append(f"answer containment / citation correctness (no generation: {reason})")
    else:
        unmeasured.append(answer_note)

    run = {
        "tag": tag,
        "mode": args.mode,
        "context": (
            "retrieved top-k chunks"
            if args.mode == "retrieval"
            else "all chunks on the gold page (oracle: retrieval bypassed)"
        ),
        "ran_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "k": args.k if args.mode == "retrieval" else None,
        "embed_model": settings.embed_model() if args.mode == "retrieval" else None,
        "retriever": args.retriever if args.mode == "retrieval" else None,
        "scope": args.scope if args.mode == "retrieval" else None,
        "name_contract": args.name_contract if args.mode == "retrieval" else None,
        "candidate_docs": args.candidate_docs if args.mode == "retrieval" else None,
        "candidate_quota": args.candidate_quota if args.mode == "retrieval" else None,
        "candidate_floor": args.candidate_floor if args.mode == "retrieval" else None,
        "retrieval_pool": args.pool_depth if args.mode == "retrieval" else None,
        "chunk_table": args.chunk_table if args.mode == "retrieval" else None,
        "rerank": (
            {
                "model": RERANK_MODEL,
                "pool": RERANK_POOL,
                "max_length": 512,
                "device": "cpu",
                "batch_size": 16,
                "note": (
                    "cross-encoder reorders the hybrid candidate pool; page_rank is the rank in "
                    "that reordered order, baseline_page_rank the rank in the same pool's original "
                    "RRF order. The pool is max(k, 50) either way, so one reorder covers every k "
                    "cut point (D25)"
                ),
            }
            if args.rerank
            else None
        ),
        "retrieval": (
            {
                "dense": "dense-only cosine, query instruction prefix, no reranking (D12/D13)",
                "lexical": "lexical-only Postgres full-text (tsvector/tsquery, 'english')",
                "hybrid": "hybrid: dense (bge cosine) + lexical (Postgres full-text), fused by RRF (k=60)",
            }[args.retriever]
            + (
                f"; two-stage: contracts ranked first (document-mean dense + document-lexical, "
                f"RRF), chunks retrieved inside the top {args.candidate_docs} (D21)"
                if args.candidate_docs is not None
                else ""
            )
            + (
                f"; then reordered by the {RERANK_MODEL} cross-encoder over {RERANK_POOL} "
                "candidates (D25)"
                if args.rerank
                else ""
            )
            + (
                f"; per-signal candidate pool fixed at {args.pool_depth}, cut points {list(ks)} "
                "of one fused ordering (depth curve, D26)"
                if args.pool_depth is not None
                else ""
            )
            if args.mode == "retrieval"
            else "bypassed (oracle context)"
        ),
        "generation": {
            "enabled": model is not None,
            "model": getattr(model, "name", None),
            "prompt_version": PROMPT_VERSION if model is not None else None,
            "temperature": 0.0 if model is not None else None,
            "response_format": "json {answer, citations}" if model is not None else None,
        },
        "cache": {
            "dir": str(cache_root or answer_cache.DEFAULT_ROOT),
            "enabled": not args.no_cache,
            "hits": counts["hits"],
            "misses": counts["misses"],
            "load_errors": counts["load_errors"],
            "write_errors": counts["write_errors"],
        },
        "db": {"reconnects": counts["db_reconnects"]},
        "gold": {
            "path": manifest["gold"]["path"],
            "count": len(items),
            "sha256": manifest["gold"]["sha256"],
            "built_at_utc": manifest["gold"].get("built_at_utc"),
        },
        "metric_definitions": METRIC_DEFINITIONS,
        "metrics": metrics,
        "wilson_intervals": run_wilson_intervals(
            metrics, len(rows), metrics.get("answered", 0)
        ),
        "wall_seconds": round(seconds, 1),
        "tokens": token_totals,
        "generation_ms_median": gen_ms[len(gen_ms) // 2] if gen_ms else None,
        "unmeasured": unmeasured,
        "items": rows,
    }

    print(f"{args.mode} mode | gold items: {len(items)} | generation: {run['generation']['model'] or 'disabled'}")
    for key, value in metrics.items():
        print(f"  {key}: {value}")
    print(
        f"  cache: {counts['hits']} hit(s), {counts['misses']} miss(es), "
        f"{counts['load_errors']} read error(s), {counts['write_errors']} write error(s); "
        f"wall {run['wall_seconds']}s"
    )
    if counts["db_reconnects"]:
        print(
            f"  note: the database connection was dropped and reopened "
            f"{counts['db_reconnects']} time(s); items are recorded, not retried silently"
        )
    if counts["write_errors"] or counts["load_errors"]:
        print(
            "  WARNING: the answer cache is broken, so this run's answers may not be reusable "
            "and a rerun can spend provider quota again. See items[].cache_*_error."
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
