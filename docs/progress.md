# Progress audit — 2026-11-30

Field-by-field status of the project, so "how much is left" is answerable without reading
`docs/results.md` end to end. Every value below is copied from a committed run file; nothing here
is a new measurement. `docs/results.md` remains the source of truth for what a number *means*.

Legend: **DONE** (built and works) · **MEASURED** (has a committed run) · **PARTIAL** (measured on
a subset or with a defect) · **TODO** (not measured) · **BLOCKED** (waiting on quota/access) ·
**NOT BUILT** (no code exists) · **REJECTED** (measured, failed its pre-registered rule).

## 1. Build milestones

| field | status | evidence |
|---|---|---|
| Step 1 — corpus: 50 CUAD PDFs + hash manifest | **DONE** | `data/raw/`, manifest hash in every run |
| Step 2a — extraction and chunking | **DONE** | page-window corpus 1,659 chunks; clause corpus 4,657 chunks (D9, D27) |
| Step 2b — schema, offline embeddings, dense retrieval | **DONE** | pgvector 0.8.7, `embedding vector(384)`, HNSW cosine |
| Step 3 — `POST /ask` with grounded generation | **DONE** | `services/api/app.py`, `packages/core/generate.py` (D15) |
| Step 4 — eval harness over a frozen 30-item gold set | **DONE** | `services/eval/`, 27 committed run files (2026-12-02) |
| Web UI — answer, cited pages, retrieved passages, error card | **DONE** | `apps/web`, proxy only (D4) |
| Default retriever = clause index at k=40 | **DONE** | `DEFAULT_CHUNK_TABLE="chunks_clause"`, `DEFAULT_K=40` (D27) |
| Prompt budget covers the API ceiling (`MAX_K=60`) | **DONE** | `MAX_CONTEXT_CHARS=56,000`, offline probe 60/60 delivered |
| Eval one-shot mode fails fast | **DONE** | `no_attempt_left` guard in `packages/core/models/gemini.py` |
| Latency harness: 2 connection arms × W workers, nearest-rank percentiles, per-request chunk hashes | **DONE** | `services/eval/run_latency.py`, `make latency` (D29) |
| API connection pool (`psycopg_pool`), `/ask` reuses connections | **DONE** | `services/api/app.py`; `CLAUSELENS_DB_POOL=0` keeps the old path for the A/B (D31) |

## 2. Product contract fields (`POST /ask`)

| field | status | note |
|---|---|---|
| `question`, `k` | **DONE** | `k` validated `1..60` |
| `retrieval_ms` | **MEASURED** | single-threaded only; median 275 ms dense (2026-11-28), 92.0 s / 30 items clause run |
| `generation_ms` | **MEASURED** | k=8 median 64.4 s, oracle median 183.3 s; **k=40 median 8.4 s on the local openai arm (D44), not Gemini** |
| `answer` | **DONE** | grounded, passages-only |
| `answer_model`, `prompt_version` | **DONE** | `gemini-3.8-flash`, prompt `v1` |
| `cited_ranks` | **DONE** | validated against the passages actually sent; model-invented ids discarded |
| `grounded` | **PARTIAL** | means "cited ≥1 *valid* passage", **not** "the cited page supports the claim" — see §5 |
| `answer_error` | **DONE** | missing key / provider failure / unusable JSON, never a 500 |
| `citations[]` (rank, chunk_id, doc_id, page, chunk_index, score, token_count, text) | **DONE** | built from our retrieval rows, never from model text |

## 3. Retrieval metric fields

| field | status | published value (run) |
|---|---|---|
| `recall@k` (exact page) | **MEASURED** | 2/30 dense k=8; 6/30 hybrid k=8; **16/30 clause k=40**, 17/30 k=60 |
| `doc_recall@k` (contract hit) | **MEASURED** | 4/30 dense k=8; 8/30 hybrid k=8; 22/30 clause k=40 |
| `identified@k`, `clause_recall_given_contract@k` | **MEASURED** | split identity holds in every run |
| `MRR@k` | **MEASURED** | 0.0222 dense k=8; 0.0656 hybrid k=8; 0.1167 clause k=60 |
| `page_or_adjacent@k` | **MEASURED** | 0.1333 dense, 0.2333 hybrid at k=8 |
| `stage1_doc_recall` | **MEASURED** | 16/30 at N=20 on `chunks` (D21); 19/30 at top-20 on `chunks_clause` (D37), 26/30 at top-40 |
| `drill_page_recall@N×c`, `drill_page_rank`, `drill_contract_recall` | **MEASURED** | 7/10/15 of 30 at 20/40/60 slots (D23) |
| `unscoped_page_recall@B` | **MEASURED** | 10/16 of 30 at 20/60 slots |
| median context tokens | **MEASURED** | 3,657 page k=8; 6,164 clause k=40; 9,169 clause k=60 |
| `span_rank`, `span_recall@k`, `span_mrr@k`, `span_coverage@k` | **MEASURED** | 6/30 (0.2000) unscoped, 24/30 (0.8000) scoped at k=40 (D34); 9/30 (0.3000) at 160/120 (D36) |
| chunking ceiling on `span_recall@k` | **MEASURED** | 24/30 (0.8000) at 160/40: 5 window seams + 1 page break, 0 spans absent from the extracted text; 28/30 (0.9333) at 160/120, the other two spans are longer than the window (D36) |
| miss taxonomy (`services/eval/diagnose_spans.py`) | **MEASURED** | stage 1 18 (6 wrong contract, 12 crowded out of k), chunking 6, gold set 0 (D34) |
| retrieval latency under concurrency | **MEASURED** | in-process clause k=40 (D30): 2,461.4 ms p50 at W=1 `reused`, 2,613.5 ms at W=4; API `/ask` over HTTP (D31): pool 1,962.8 ms p50 at W=1 and 1,868.7 ms at W=4 vs no-pool 4,194.0 / 3,297.4; 720/720 sets equal |
| other chunk windows than 160/40 | **TODO** | one window size measured; page-crossing (D35, ceiling 0.7000) and 120-token overlap (D36, ceiling 0.9333, page recall down) were measured and rejected; any other size is a new pre-registration |

## 4. Answer metric fields

| field | status | published value |
|---|---|---|
| `answer_coverage` | **MEASURED** | 12/30 (k=8 retrieval, 2026-11-28); 13/20 (oracle, 2026-11-29); 0/20 Gemini clause k=40 (quota, not model); **20/20 k=40 openai arm** |
| `answer_span_f1` | **MEASURED** | 0.1834 (12 answered, k=8); **0.7049 (13 answered, oracle)**; **0.2538 (20 answered, k=40 openai arm)** |
| `citation_sentence_support_rate` | **MEASURED (partial)** | 0.3208 (17/53, k=8); **0.7000 (14/20, oracle)**; no k=40 answers (D32) |
| `citation_answer_support_rate` | **MEASURED (partial)** | 0.0000 (0/12, k=8); **0.6154 (8/13, oracle)**; no k=40 answers (D32) |
| `answer_span_hit@0.5` | **MEASURED** | 0/30 k=8; 10/20 oracle; **2/20 k=40 openai arm** |
| `answer_citation_correct` | **MEASURED** | 0/30 k=8; 13/20 oracle (given the page); **4/20 k=40 openai arm** |
| `grounded` | **MEASURED** | 12/12 k=8; 13/13 oracle; **20/20 k=40 openai arm** |
| `answer_containment` (legacy) | **MEASURED** | 2/20 oracle — kept only for continuity with 2026-11-28 |
| input/output tokens per answer | **MEASURED** | ≈1,078 in / 83 out oracle; ≈3,524 in / 150 out k=8 (retry-inflated); **median 8,687.5 in / 78 out at k=40 (openai arm)** |
| generation latency at the clause default | **TODO** | ~6.2k passage tokens, never generated |
| cost per question in currency | **TODO** | free tier, $0.00; no paid price ever observed |
| citation faithfulness (does the cited page support the claim?) | **MEASURED (partial)** | cross-encoder support, not entailment: 17/53 sentences, 0/12 answers (k=8); 14/20 sentences, 8/13 answers (oracle); no k=40 answers (D32) |

## 5. Hypotheses ledger — what was tried and what it bought

| lever | decision | measured effect | status |
|---|---|---|---|
| hybrid dense + full-text (RRF) | **D19 adopted** | page recall@8 2/30 → 6/30, contract 4 → 8 | **DONE** |
| contract-identification stage (N=20) | D21 not adopted | stage-one 16/30, page recall unchanged 6/30 | **REJECTED** |
| per-contract drill-down | D23 not adopted | −1 to −3 items vs equal-budget unscoped | **REJECTED** |
| cross-encoder reranker | D25 not adopted | 3/30 at k=8 vs 6/30; 18.5 s/query | **REJECTED** |
| deeper context (page chunks, up to 60) | D26 not adopted | 16/30 at k=60, 7× the k=8 tokens | **REJECTED on price** |
| clause-level chunks (160/40) | **D27 adopted** | 16/30 at k=40 for 6,164 tokens; k=8 parity at 1,273 | **DONE** |
| generation at clause k=40 | D28 pre-registered | Gemini: 0/20 (quota). OpenAI-compatible arm (D44): 20/20 answered, span F1 0.2538, 2/20 span hits, 4/20 citation-correct, 20/20 grounded | **MEASURED** |
| span metric + miss taxonomy (D34) | diagnostic, no lever changed | stage 1 18/30, chunking 6/30, gold set 0/30; all 18 stage-one items are span hits when scoped | **DONE** |
| page-crossing windows (160/40, D35) | D35 not adopted, code removed | chunking ceiling 24/30 → 21/30, `span_recall@40` 6/30 → 7/30; 1 item gained at a page break, 4 lost at the new seams; 64 of 1,025 pages lose their own chunk start | **REJECTED** |
| wider overlap (160/120, D36) | D36 not adopted | ceiling 24/30 → 28/30; `span_recall@40` 6/30 → 9/30 (+3, exact McNemar p=0.375); page recall 11/30 → 9/30, contract 23/30 → 19/30; index 2.6×; scoped 23/30 vs 24/30 | **REJECTED on cost** |
| stage-one fusion variants (D37) | D37 not adopted | RRF 1:1, dense-only, 2:1, 3:1, 1:2 and the best-of oracle all give 19/30 at N=20; lexical matches 9/30 questions | **REJECTED** |
| per-contract normalised magnitudes (D42) | D42 not adopted | `recall@40` 0.4000 → 0.3667 (1 vs 0 page items, exact McNemar p=1.0000); `span_recall@40` 7/30 → 6/30 (1 vs 0, p=1.0000); identified 19 → 19; `span/given-page` 0.5833 → 0.5455; repairs D41's coverage (7 → 19 contracts) but does not beat rank fusion | **REJECTED** |
| lexical magnitude stage two (D41) | D41 not adopted | `recall@40` 0.4000 → 0.1667 (7 vs 0 page items, exact McNemar p=0.0156); `span_recall@40` 7/30 → 4/30 (4 vs 1, p=0.3750); identified 19 → 7; but `span_recall_given_page@40` 0.5833 → 0.8000 | **REJECTED** |
| remove rejected stage-two paths (D38-D40) | deleted | `retrieve_quota`, `retrieve_floor_then_pool`, `--candidate-quota`, `--candidate-floor`, `db.chunk_texts_with_counts` and `tests/test_quota.py` (9 tests) gone; run files and D38-D40 kept as evidence | **DONE** |
| remove rejected read-time expansion (D43) | deleted | `retrieve_expanded`, `_merge_texts`, `_passage_tokens`, `--candidate-neighbours`, `db.chunk_neighbourhood` and `tests/test_expand.py` (12 tests) gone; both run files and D43 kept as evidence, code at `aec3544` | **DONE** |
| provider-independent generation path (D44) | adapter added, 429 retry cut | `GENERATOR=openai` builds `packages/core/models/openai_compatible.py` (stdlib HTTP, `/chat/completions`, temperature 0, optional JSON mode); prompt, JSON contract, citation validation and cache unchanged, Gemini stays the default; 14 fake-transport tests plus a loopback endpoint probe; a 429 is now recorded, not retried | **DONE** |
| k=40 answer arm through the new path (D44) | run 2026-12-06 | `docs/runs/20261206T162447Z-clause40-answers-openai.json`: local Ollama 0.40.21, `clauselens-qwen3b` (qwen2.5:3b-instruct, num_ctx 16384), 20/20 answered; 15 of 20 rows were cache hits because the gold set asks 6 distinct questions; Gemini at k=40 stays `TODO` | **DONE** |
| read-time neighbour-window expansion (D43) | D43 not adopted | pooled N=20 selection unchanged; merged neighbourhood keeps page `recall@40` 0.4000 (12/30) and lifts `span_recall@40` 7/30 → 10/30 (g011, g016, g022; exact McNemar p=0.2500), `span_coverage@40` 0.5421 → 0.6511, `span/given-page` 0.5833 → 0.8333; median passage tokens 6,151 → 15,665.5 (2.55×), over the pre-registered 2.5× cap | **REJECTED on cost** |
| remove rejected normalised stage two (D42) | deleted | `retrieve_normalised`, `_normalise_per_contract`, `--candidate-normalise`, the `normalise` plumbing, `db.chunk_texts_with_counts` and `tests/test_normalised.py` (8 tests) gone; run file and D42 kept as evidence | **DONE** |
| floor + fill at N=30 (D40), the rule's own regime | D40 not adopted | `recall@40` 0.3333 in both arms (1 vs 1 page, p=1.0000); `span_recall@40` 5/30 pooled vs 4/30 floor (1 vs 0, p=1.0000); MRR 0.1193 → 0.0942, span MRR 0.0711 → 0.0260; `identified@40` 21 → 25, which is stage-one's own 25/30 | **REJECTED** |
| per-contract floor + pooled fill (D39) | D39 not adopted | N=20: `span_recall@40` 7/30 in both arms (0 discordant), `recall@40` 0.4000 → 0.3667, MRR 0.1038 → 0.0948; N=40: 40 candidates × 1 floor chunk fills all 40 slots, so the arm equals the D38 Q=1 quota exactly (0 discordant) and spans fall 6/30 → 4/30 | **REJECTED** |
| per-contract chunk quota (D38) | D38 not adopted | `recall@40` 0.4000 → 0.3667 (N=20), 0.3667 → 0.3667 (N=40); `span_recall@40` 0.2333 → 0.1667 and 0.2000 → 0.1333; `identified@40` 21 → 26 at N=40 Q=1, which equals the stage-one ceiling, but each contract gets one chunk and only 4 put a span in the budget; no paired difference significant (span 0 vs 2, p=0.5000) | **REJECTED** |
| prompt v2 / query rewrite / multi-clause gold | — | never defined | **NOT BUILT** |

## 6. What is left, in dependency order

Sizes are planning estimates, not measurements.

| # | item | size | needs | blocked by |
|---|---|---|---|---|
| 1 | D28 run: clause k=40, first 20 items, publish coverage + F1 + citations + latency | **S** — 1 command, 20 requests, then 5 doc edits | an available model and an unspent daily allowance, or a paid key | **attempt 3 (2026-12-02): 0/20, 19×503 + 1×429 per-minute; attempt 4 (later same day): 1-item probe, 429 daily quota; see D28** |
| 2 | Pair the k=40 answers against `20261129T134037Z-oracle20.json` | **S** — 1 command | #1 | #1 |
| 3 | 30-item retrieval-mode answer run (the whole gold set) | **M** — 30 requests | billing **or** 2 more free-tier days | quota |
| 4 | 30-item oracle run (23 items still unmeasured) | **M** — 30 requests | billing **or** 2 days | quota |
| 5 | Write D28's outcome and the first answer number at the adopted default into `docs/results.md` | **S** | #1, #2 | #1 |
| 6 | Generation latency under concurrency (retrieval latency is measured: D30/D31) | **M** — a run | generation burns requests | quota |
| 7 | Cost per question in currency | **S** — one paid call, record the price source | billing enabled | billing decision |
| 8 | Citation verification: does the cited page support the answer? | **DONE (partial)** — verifier + offline re-grade on the two answered runs; no k=40 answers | — | — |
| 9 | Broaden the gold set: 2 of CUAD's 41 clause types are covered | **DONE (partial)** — expanded to 6 types, 5 items each (D33); 35 types remain | — | design choice |
| 10 | Prompt v2 (only if #1 shows the answer step is the cap) | **M** — pre-register, then measure against prompt v1 | #1's number | #1 |
| 11 | Other chunk windows (e.g. 100/20, 220/40) | **M** — ingest + embed + a pre-registered sweep | — | discretionary |
| 12 | UI-level verification (the page renders and cites what the API returns) | **S** — manual pass, no numbers | running API | discretionary |

**Counts.** Of the 26 metric rows in §3–§4, **23 carry a published number** (citation
faithfulness only on the 12 + 13 answered items), and 3 are `TODO` (other chunk windows,
generation latency at the clause default, currency cost). Two runs are the near-term critical
path (#1, #2), and both are `S`. The remaining honest work is **one answer number at the adopted
default**, **the still-missing k=40 faithfulness number** (it needs an answer first), and
**coverage beyond six clause types** — everything else is either a rejected hypothesis or polish.

## 7. Known defects carried forward

- `grounded` is weaker than its name: it validates citation *ranks*, never whether the cited page
  answers the question. The D32 verifier now scores the stored answers, but it is a cross-encoder
  support proxy, not entailment, and there are no k=40 answers to score.
- The gold set is 30 items over 6 of 41 CUAD clause types (D33: governing law, termination for
  convenience, cap on liability, change of control, IP ownership assignment, non-compete), 5 items
  each. Prior two-type numbers are historical and not directly comparable to runs on this gold set.
- `answer_coverage` at k=40 is 0/20 in two committed attempts. Those files are evidence about the
  provider, not about the model; they must never be quoted as answer quality.
- Generation latency has been measured at two context sizes (k=8, oracle page) and never at the
  adopted 6.2k-token context.
- **Span recall is capped by chunking at 24/30 (0.8000, D34).** Six gold spans cannot be one
  160-token chunk: g024's span is 217 tokens, g017 continues over a page break that windows never
  cross, and four are cut at a window seam. Page-level `recall@k` is unaffected, but `span_recall@k`
  cannot exceed the ceiling, and at 40 slots the context often carries only half a clause
  (`span_coverage@40` 0.5229 unscoped). Crossing page breaks lowered the ceiling to 21/30 (D35), so
  those six were window-alignment items, not page-break items; a 120-token overlap lifts the ceiling
  to 28/30 (D36) but leaves the recall gain unsupported and lowers page recall, so the adopted
  corpus stays at 160/40. The two remaining spans (133 and 217 words) are longer than the window.
- **`hnsw.ef_search` defect: fixed 2026-12-01 (D30).** `ensure_ef_search` is now a context manager
  that sets the GUC transaction-local (`set_config(..., true)`) in the same transaction as the
  scan (`packages/core/db.py`); the three callers run their SELECT inside it. The D30 re-measurement
  returned 0 differing sets out of 720 (set-equivalence 1.0000), against 5/720 in D29's defective
  path. Published run: `docs/runs/20261201T133352Z-latency40.json`.
