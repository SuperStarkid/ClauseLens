# Committed eval run files

Byte-for-byte copies of the runs whose numbers appear in `docs/results.md` and
`docs/cost-log.md`, so a fresh clone can trace a published number to the run that produced it.
The runner writes to `services/eval/runs/` (gitignored); a run is copied here when its numbers
are published, and never edited afterwards.

| file | what it is |
|---|---|
| `20261128T192629Z-full.json` | retrieval baseline, 30 gold items, k=8, dense only — the 0.0667 recall@8 |
| `20261128T192646Z-fast.json` | 10-item subset from the same day — a subset, not a second measurement |
| `20261128T195209Z-answers.json` | first run with generation, 30 items: 12 answered, 18 provider failures (10 × 503, 8 × 429) |
| `20261129T045955Z-lexical.json` | lexical-only ablation, 30 items, k=8 |
| `20261129T050212Z-hybrid.json` | hybrid (dense + full-text, RRF k=60) adopted as default, 30 items, k=8 |
| `20261129T101248Z-unscoped-hybrid.json` | the published unscoped hybrid baseline, 30 items, k=8 |
| `20261129T101623Z-scoped-hybrid.json` | retrieval restricted to the gold contract — the retrieval ceiling |
| `20261129T101943Z-namecontract-hybrid.json` | identification ablation: question rewritten to name the contract |
| `20261129T115722Z-unscoped-k20.json` | unscoped hybrid at k=20 |
| `20261129T120221Z-twostage20-k20.json` | two-stage, N=20 contracts, k=20 (D21) |
| `20261129T120710Z-twostage50-k8.json` | plumbing check: N=50 reproduces the unscoped run exactly |
| `20261129T121239Z-twostage20-final.json` | two-stage, N=20, k=8 — stage-one contract recall 16/30 |
| `20261129T123434Z-drill20x3.json` | per-contract drill-down at slot budgets 20/40/60 (D23, negative) |
| `20261129T133715Z-oracle20.json` | **oracle (generation-only)**, first 20 items: 13 answered, 7 provider failures (2 × 503, 5 × 429) (D24) |
| `20261129T134037Z-oracle20.json` | cache replay of the oracle run: same 13 answers, adds run-level token totals (D24) |
| `20261130T080622Z-rerank20.json` | cross-encoder rerank of the hybrid 50-candidate pool, 30 items: 3/30 at k=8 vs 6/30 baseline, 8/30 at k=20 vs 8/30 (D25, not adopted) |
| `20261130T081536Z-depth60.json` | retrieval-depth curve 20/30/40/50/60 slots with a fixed 60-deep fusion, 30 items: 10/30 to 16/30 pages, ceiling 16/30 (D26, not adopted on the token budget) |
| `20261130T083506Z-clause60.json` | clause-level curve **before** the `hnsw.ef_search` fix: 15 items got a 44-slot pool, so its 18/30 at k=60 is a defect measurement, not a result (D27) |
| `20261130T084526Z-depth60-fix.json` | the D26 page-chunk protocol re-run with the HNSW cap raised: every D26 metric reproduces unchanged (D26 correction) |
| `20261130T084706Z-clause60-fix.json` | clause-level curve with the cap fixed, 30 items: 6/30 at k=8, 16/30 at k=40, 17/30 at k=60 for 9,169 tokens — the adopted corpus (D27) |
| `20261130T123335Z-clause40-answers.json` | generation at the adopted default (clause, k=40), first 20 items: **0 answered** — 7 × 503 (retried 3×, spending the day) then 13 × 429 (D28, failed attempt) |
| `20261130T123759Z-clause40-answers.json` | same protocol after the per-minute-429 fix: **0 answered**, 20 × 429 daily wall (D28, failed attempt) |
| `20261130T165909Z-latency40.json` | retrieval latency at the clause k=40 default, 30 items × 3 passes × 8 configurations (2 connection arms × 1/2/4/8 workers), 720 requests, 0 errors: 1,729.9 ms p50 at W=1 `reused`, 2,419.8 ms at W=4; 715/720 sets equal to baseline (D29) |
| `20261201T133352Z-latency40.json` | same protocol as D29, measured on the fixed path (D30): `hnsw.ef_search` set transaction-local in the same transaction as the scan; 720 requests, 0 errors, 0 differing sets (set-equivalence 1.0000); 2,461.4 ms p50 at W=1 `reused`, 2,613.5 ms at W=4 |
| `20261201T143118Z-api-latency40.json` | `/ask` over HTTP (uvicorn, generation disabled), 30 items × 3 passes × 2 DB arms (pool / no-pool) × W 1/2/4/8, 720 requests, 0 errors, 0 differing sets: pool http p50 1,962.8 ms vs no-pool 4,194.0 ms at W=1; 1,868.7 vs 3,297.4 at W=4; server `retrieval_ms` p50 within 12% across arms (D31) |
| `20261201T161929Z-citation-faithfulness.json` | derived re-grade (not an eval run) of the two answer runs: `BAAI/bge-reranker-base` support >= 0.5; k=8 17/53 sentences and 0/12 answers, oracle 14/20 and 8/13, beside `answer_span_f1` 0.1834 / 0.7049 (D32) |

The `-citation-faithfulness.json` file is a derived report over two stored runs, not a new eval
run; it makes no generation or retrieval call and the source run files are unchanged.

Each file carries its own configuration: embed model, generation model and prompt version, k,
gold-set sha256, per-item ranks/citations/answers, metric definitions and the `unmeasured` list.
`docs/results.md` quotes these values and nothing else.

Two schema notes for readers of older files:

- The 2026-11-28 files predate the `mode` field (they are all retrieval mode) and the
  `answer_coverage` metric; `answered: 12` and the per-item flags hold the same information, so
  the rates are re-derivable.
- Stub-model runs (`stub-v1`, used to verify the harness without spending quota) are **not**
  committed. They are harness proofs, cost nothing to regenerate, and their metrics are
  artefacts of a fixed reply — quoting them as answer quality would be wrong (D16).

`docs/results.md` is still the source of truth for what a number *means*; these files are the
evidence for what was measured.

A metric may also be derived from a committed file **without** a new run:
`uv run python -m services.eval.report <file>` reads the per-item ranks and prints contract hit
vs. clause-page recall at each k, per clause, and the items whose contract was found but whose
page was not. That is how the split in `docs/results.md` was produced from
`20261128T192629Z-full.json` — the file was not edited, and no retrieval was re-run.

`uv run python -m services.eval.audit_pages --run <file>` goes one level deeper, still offline and
still without a model call: it re-reads the source PDFs and the stored chunks to check whether a
page miss is a wrongly derived `expected_page` or a clause that continues over a page break. Its
verdicts for this run are in `docs/results.md`; the tool is a diagnostic, not a metric (D18).
