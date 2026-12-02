# ClauseLens — specification (DRAFT FOR APPROVAL)

> **STATUS: DRAFT. NOT APPROVED. NOT AUTHORITATIVE.**
>
> This document was drafted on 2026-12-02 from two sources only:
> `README.md` and `docs/progress.md`, at commit `8a2515c`.
>
> No requirement below was verified against the source code. No milestone was
> started. Nothing in this file was measured. Every number that appears is a
> value recorded in the source documents, not a target and not a new result.
>
> This draft exists because the requested `CLAUSELENS_SPEC.md` was not present
> in the repository or in the git history. Section 10 lists what the two source
> documents do not define. Section 8.1 proposes Milestone A. Section 8.2
> proposes Milestone B. Approval of this draft, or a corrected version of it,
> is required before any verification or implementation work begins.

## 1. Purpose

ClauseLens is a cited question-answering system over commercial contracts. It
answers a natural-language question from retrieved contract passages and returns
the document and page that each answer relies on. It has a published evaluation
harness over a frozen gold set.

Source: `README.md` opening paragraph.

## 2. Scope of the baseline

The source documents describe the project as a "Week 1 deliberately naive
end-to-end baseline". The baseline covers a corpus, extraction and chunking,
embeddings and retrieval, an HTTP question-answering endpoint with grounded
generation, an evaluation harness, and a web interface.

Source: `README.md` opening and progress narrative; `docs/progress.md` §1.

## 3. Functional requirements

Each requirement below is copied or paraphrased from the named source. The
source reference is given in brackets.

**FR-1 — Corpus.** The system must use 50 contracts from CUAD v1, fetched as
born-digital PDFs, plus a hash manifest. [`README.md` Data; `progress` §1]

**FR-2 — Extraction.** The system must extract text from the PDFs with
`pdfplumber`. [`README.md` Data; `progress` §1]

**FR-3 — Chunking.** The system must produce fixed-window chunks. Two corpora
exist: a page-window corpus (`chunks`, 1,659 chunks) and a clause corpus
(`chunks_clause`, 4,657 chunks). No chunk may exceed bge's 512-token limit.
[`README.md` Data, Chunks; `progress` §1]

**FR-4 — Storage.** The system must store chunks in Postgres with the pgvector
extension. The embedding column is `vector(384)`. An HNSW index with
`vector_cosine_ops` must exist. [`README.md` progress; `progress` §1]

**FR-5 — Provenance.** The database must record corpus provenance in
`corpus_meta`: embedding model, dimension, chunk count, and chunk source.
[`README.md` progress]

**FR-6 — Embeddings.** The system must compute embeddings offline with
`BAAI/bge-small-en-v1.5` at dimension 384. [`README.md` progress]

**FR-7 — Retrieval.** The system must support dense retrieval, lexical
retrieval, and hybrid retrieval. The hybrid retriever must fuse the two signals
by reciprocal rank fusion. [`README.md`; `progress` §1, §5]

**FR-8 — Default retrieval setting.** The default retrieval corpus must be the
clause index at k=40. [`progress` §1]

**FR-9 — One code path.** The API and the evaluation runner must call the same
retrieval function. Retrieval logic must not be duplicated in the API or the UI.
[`README.md`; `progress` §2]

**FR-10 — Question endpoint.** The system must serve `POST /ask`. The request
must accept a `question` and a `k` value. The value of `k` must be validated in
the range 1 to 60. [`progress` §2]

**FR-11 — Grounded generation.** With a configured model key, the system must
answer from the retrieved passages only. The model must receive no other
context. [`README.md` Step 3; `progress` §2]

**FR-12 — Answer metadata.** The response must include `answer`,
`answer_model`, and `prompt_version`. [`progress` §2]

**FR-13 — Citations.** The response must include a `citations[]` array. Each
citation must contain rank, chunk id, document id, page, chunk index, score,
token count, and text. Citation objects must be built from retrieval rows, never
from model output. [`progress` §2]

**FR-14 — Cited ranks.** The response must include `cited_ranks`. Cited passage
numbers must be validated against the passages that were sent. Numbers outside
the sent range must be discarded. [`progress` §2]

**FR-15 — Grounded flag.** The response must include `grounded`. The flag is
true only when at least one valid citation survives validation. [`progress` §2]

**FR-16 — Degraded operation.** A missing model key or a provider failure must
not block retrieval. In that case the response must return the citations and an
`answer_error` field. The endpoint must not return HTTP 500 for this condition.
[`README.md` Step 3; `progress` §2]

**FR-17 — Timing fields.** The response must include `retrieval_ms` and
`generation_ms`. [`progress` §2]

**FR-18 — Evaluation harness.** The system must score a frozen 30-item CUAD
gold set through the same retrieval call as the API. When a model key is
present, it must use the same generation call. [`README.md` Step 4]

**FR-19 — Evaluation modes.** The harness must support a retrieval mode and an
oracle mode. In oracle mode the gold page is given to the model and retrieval is
bypassed. Results from the two modes must be reported separately and must never
be merged. [`README.md` Step 4; `progress` §1]

**FR-20 — Gold set integrity.** The gold set must be frozen from CUAD span
annotations and must record a hash. The questions must not be selected or
rephrased with reference to measured results. [`README.md`; `progress` §1]

**FR-21 — Answer cache.** Successful answers must be cached. The cache key must
include the model, the prompt version, the system instruction, and the exact
prompt text. Only successes may be cached. Cache read and write failures must be
reported, not swallowed. [`README.md` Step 4]

**FR-22 — Stub mode.** The harness must run both modes with no key and no quota
by using a fixed deterministic stub answer through the real code path.
[`README.md` Step 4]

**FR-23 — Run records.** Each run must be written to a run file. A published run
file must be committed under `docs/runs/`. [`README.md` Step 4; Reproducibility]

**FR-24 — Web interface.** The system must provide a Next.js App Router page
with a thin `/api/ask` proxy route. The UI must not re-implement retrieval.
[`README.md` Web UI; `progress` §1]

**FR-25 — UI content.** The UI must render the answer with its model and prompt
version. It must render a cited-pages list built from `cited_ranks`. It must
render every retrieved passage with document, page, score, and whether the
answer used it. [`README.md` Web UI]

**FR-26 — UI error handling.** When `answer_error` is set, the UI must show the
error and must still show the retrieved passages. The proxy must relay the API
status and body unchanged. The proxy must not re-implement validation. When the
API is not running, the proxy must return HTTP 502 with the start command.
[`README.md` Web UI]

**FR-27 — Connection reuse.** The API must reuse database connections through a

connection pool. A documented switch must restore the per-request path for the
latency A/B. [`progress` §1]

**FR-28 — Latency harness.** The system must provide a retrieval latency harness
that measures two connection arms across worker counts, reports nearest-rank
percentiles, and records per-request chunk hashes. [`progress` §1]

**FR-29 — Answer-faithfulness report.** The system must report whether a cited
passage supports each answer sentence, beside `answer_span_f1`, on the existing
answer runs. The published method is a cross-encoder support proxy, not NLI
entailment. [`progress` §4, §7]

## 4. Response contract

The `POST /ask` response must contain these fields. Field-level status is copied
from `docs/progress.md` §2.

| Field | Requirement |
|---|---|
| `question`, `k` | accepted; `k` validated 1..60 |
| `retrieval_ms` | present |
| `generation_ms` | present |
| `answer` | present when generation succeeds |
| `answer_model`, `prompt_version` | present when generation succeeds |
| `cited_ranks` | present; validated against the sent passages |
| `grounded` | present; true only when at least one valid citation exists |
| `answer_error` | present when generation is unavailable or fails |
| `citations[]` | present; built from retrieval rows |

Source: `docs/progress.md` §2.

## 5. Evaluation metric requirements

The harness must report the retrieval metrics in `docs/progress.md` §3 and the
answer metrics in `docs/progress.md` §4. The required metric names are:

**Retrieval:** `recall@k` (exact page), `doc_recall@k`, `identified@k`,
`clause_recall_given_contract@k`, `MRR@k`, `page_or_adjacent@k`,
`stage1_doc_recall`, `drill_page_recall@N×c`, `drill_page_rank`,
`drill_contract_recall`, `unscoped_page_recall@B`, median context tokens,
retrieval latency under concurrency.

**Answer:** `answer_coverage`, `answer_span_f1`, `citation_sentence_support_rate`,
`citation_answer_support_rate`, `answer_span_hit@0.5`, `answer_citation_correct`,
`grounded`, `answer_containment` (legacy), input and output tokens per answer,
generation latency, cost per question in currency.

Source: `docs/progress.md` §3–§4.

## 6. Data, licensing, and attribution requirements

**DR-1.** The contract source is CUAD v1 at
`https://huggingface.co/datasets/theatticusproject/cuad` (DOI
10.5281/zenodo.4595826). The CUAD annotations are CC BY 4.0.

**DR-2.** The project must state that the contracts are public SEC EDGAR
filings, and that the dataset authors make no warranty about the licence status
of the underlying contracts.

**DR-3.** The project must credit Hendrycks et al., *CUAD: An Expert-Annotated
NLP Dataset for Legal Contract Review*, NeurIPS 2021 Datasets & Benchmarks.

Source: `README.md` Data.

## 7. Reproducibility requirement

Every number in `docs/results.md` must come from a recorded run. Each number must
carry the date, the model name, the prompt version, and the dataset hash. An
unmeasured value must be written as `TODO`, never estimated. The run file must be
committed under `docs/runs/` when a number is published.

Source: `README.md` Reproducibility rule.

## 8. Milestone structure in the source documents

The source documents do not define milestones A, B, or C. They define these
build steps:

| Source label | Content | Recorded status |
|---|---|---|
| Step 1 | Corpus: 50 CUAD PDFs plus hash manifest | DONE |
| Step 2a | Extraction and chunking | DONE |
| Step 2b | Schema, offline embeddings, dense retrieval | DONE |
| Step 3 | `POST /ask` with grounded generation | DONE |
| Step 4 | Evaluation harness over the frozen 30-item gold set | DONE |
| Web UI | Answer, cited pages, retrieved passages, error card | DONE |

Source: `docs/progress.md` §1.

### 8.1 Proposed Milestone A — Offline verification gate

**Status: approved 2026-12-02 (section 8.1 as written). Built and checked
2026-12-02. The check results are in `docs/implementation-record.md`.**

**Why this is first.** The source documents record FR-1 to FR-29 as done, but
the repository has no test suite and no test runner (section 10, item 26). The
published claims can be checked only by rerunning database and model work. Every
later milestone changes code. A change cannot be verified without a gate. This
milestone builds that gate. It needs no quota, no database, and no model key, so
it can complete without an external restriction.

**Outcome.** One command runs a deterministic suite. The suite locks the pure
logic and the response contract. An implementation record maps each FR to its
code and to one check.

**In scope.**

- A test suite under `tests/`, using only the Python standard library
  (`unittest`).
- Tests for these pure functions and contracts:
  - `packages.core.generate.parse_model_json` — answer extraction, citation
    coercion, invalid citation removal, missing-answer rejection.
  - `packages.core.generate.build_prompt` — passage numbering, size budget,
    truncation marker.
  - `packages.core.retrieve._rrf_order` and `_rrf_fuse` — fusion order and
    score, set preservation.
  - `packages.core.db.vector_literal` — fixed precision.
  - `packages.core.db._table` — allowlist rejection.
  - `services.eval.regrade_citations.split_sentences` — sentence and bullet
    split.
  - The support-rate aggregation in `services.eval.regrade_citations`.
  - The `POST /ask` response field set in section 4, built with the stub model.
- A single documented command.
- A `make test` target and one line in `README.md`.

**Out of scope.** Database queries, model requests, evaluation runs, the web UI,
quota use, and any change to runtime behaviour.

**Acceptance conditions.**

| Id | Condition | Check |
|---|---|---|
| AC-A1 | The suite runs and passes. | Run `uv run python -m unittest discover -s tests -t .`. Record the exit status and the test count. Pass requires exit status 0. |
| AC-A2 | The suite is offline. | Run AC-A1 with `DATABASE_URL` and `GEMINI_API_KEY` unset. A guard test replaces `socket.socket` with a function that raises, and asserts that no test opens a socket. Pass requires exit status 0. |
| AC-A3 | No new runtime dependency. | Run `git diff --exit-code -- pyproject.toml uv.lock`. Pass requires exit status 0. The suite must import only the standard library and project modules. |
| AC-A4 | Each named function has a known-answer test. | List the test ids. Each test asserts one exact expected value. Pass requires one passing test id for each function in the in-scope list. |
| AC-A5 | A broken assertion fails the suite. | In a scratch copy, change one expected value. Run AC-A1. Record the exit status. Pass requires a non-zero exit status and a failure message that names the test. Delete the scratch copy. |
| AC-A6 | The response contract is locked. | One test builds an `Answer` with the stub model and asserts that its payload keys equal the section 4 field set exactly. Pass requires exit status 0. A missing or extra key must fail the test. |
| AC-A7 | Runtime code is unchanged. | Run `git diff --stat` against the commit before this milestone. Pass requires changes only in `tests/`, `Makefile`, `README.md`, and `docs/implementation-record.md`. |
| AC-A8 | The record is complete. | Count the rows in the updated implementation record. Pass requires one row for each of FR-1 to FR-29 and DR-1 to DR-3, and each row names the check that produced its verdict. |

**Exit criteria.** All eight checks pass, and their actual output is recorded in
`docs/implementation-record.md`. If a check fails, the milestone is not
complete, and the failure is recorded as a failure.

**Recorded restriction.** None expected. This milestone does not use the
database, the model provider, or the network.

**Dependency.** Milestone B can start only after AC-A1 to AC-A8 pass.

### 8.2 Proposed Milestone B — Dependency-backed verification

**Status: approved 2026-12-02. In progress. The checks that need no database
are running; the database and UI checks are not started.**

**Why this is next.** Milestone A verified 20 of the 32 requirements by test or
inspection. Twelve requirements still have no verdict: FR-4, FR-5, FR-6, FR-16,
FR-18, FR-20, FR-21, FR-23, FR-25, FR-26, FR-27, and FR-28. These need the
database, the model path, a run, or the web UI. `docs/implementation-record.md`
recorded this set as "nine"; its own table has twelve rows, and the sentence is
corrected to "twelve".

**Outcome.** Every remaining requirement has a recorded verdict backed by a
command or an observation. Each verdict is PASS, FAIL, or BLOCKED. A BLOCKED
verdict names the external restriction.

**Preconditions.**

- `.env` holds `DATABASE_URL`. The checks read the database and do not write to
  it.
- No generation quota is spent. The checks use `StubModel` and `--stub-answer`.
- Bun and the Next.js app are available for the UI checks.
- If a precondition is missing, the affected check is BLOCKED and the
  restriction is recorded. It is not marked passed.

**In scope.**

- New checks under `tests_integration/`, outside `tests/`, so the offline suite
  and its command do not change.
- A documented command, and a `make verify-b` target that wraps it.
- A verdict row per requirement in `docs/implementation-record.md`.
- A defect found by a check is reported. A fix is a separate decision and is
  not part of this milestone.

**Out of scope.** New features, prompt changes, retrieval changes, quota
spending, deployment, and any runtime change that a check does not require.

**Acceptance conditions.**

| Id | Req | Condition | Check |
|---|---|---|---|
| AC-B1 | FR-4 | The pgvector schema is present and correct. | Query `information_schema.columns` for `chunks.embedding`; PASS requires type `vector`. Query `pg_indexes` for `chunks_embedding_idx`; PASS requires `hnsw` and `vector_cosine_ops`. Query the table list; PASS requires `chunks`, `chunks_clause`, and `corpus_meta`. Record the query output. |
| AC-B2 | FR-5 | `corpus_meta` records provenance that agrees with the database. | Select the four keys named in `README.md`. PASS requires `embedding_model` non-empty, `dimension` equal to the embedding column's dimension, `chunks` equal to `count(*)` of `chunks`, and `chunk_source` a path that exists. Record the values. |
| AC-B3 | FR-6 | The embeddings match the recorded model and limits. | PASS requires `corpus_meta.embedding_model = 'BAAI/bge-small-en-v1.5'`, `count(*)` of `chunks` equal to `corpus_meta.chunks`, 50 distinct `doc_id`, zero rows with `token_count > 512`, zero rows with a null `embedding`, and the same token and null checks on `chunks_clause`. Record each count. |
| AC-B4 | FR-16 | Degraded `/ask` returns citations and an error, never 500. | With `TestClient` and a dependency override for the database connection, patch `services.api.app.retrieve` to return two fixed hits. Case A: patch `services.api.app.get_model` to return `None`. Case B: return a model whose `generate` raises `ModelError`. PASS requires HTTP 200 in both cases, `answer` null, `answer_error` non-empty, and two citations. No network. |
| AC-B5 | FR-18 | The eval harness runs the retrieval and oracle modes on the gold set. | Run `uv run python -m services.eval.run_eval --limit 2 --stub-answer '{"answer":"Stub.","citations":[1]}' --tag milestone-b`, then the same with `--mode oracle --tag milestone-b-oracle`. PASS requires exit status 0 for both, and each run file has 2 items, `k=40`, `chunk_table=chunks_clause`, retrieval metrics for the retrieval mode, and an answer per item. Record both paths. |
| AC-B6 | FR-20 | The gold set matches its recorded hash. | Run `uv run python -m services.eval.check_gold`. PASS requires exit status 0 and output that states the hash matches. Record the output. |
| AC-B7 | FR-21 | The answer cache stores successes and reports failures. | Run the AC-B5 retrieval command twice. PASS requires the second run to report cache hits greater than zero and write no new entry. Then place one malformed file at a cache key and run once more. PASS requires a reported warning and a non-empty `cache.write_errors`, and the run must still complete. Record the counts. |
| AC-B8 | FR-23 | A run record is complete, and a stub run is never published as a measurement. | Check A: a committed real run under `docs/runs/` contains `tag`, `ran_at_utc`, `generation.model`, `prompt_version`, `mode`, `k`, the gold-set hash, and one row per item. Check B: the AC-B5 run file has `generation.model = 'stub-v1'` and is not under `docs/runs/`. Check C: no file under `docs/runs/` has a model name that contains `stub`. PASS requires A, B, and C. Record the paths and the model strings. |
| AC-B9 | FR-27 | The API reuses pooled connections and keeps the old path. | Start `TestClient(app)` so the lifespan runs. PASS requires `app.state.pool` is not `None` and `GET /health` returns 200. Then set `CLAUSELENS_DB_POOL=0`, start again, and PASS requires `app.state.pool` is `None` and `/health` returns 200. Record both results. |
| AC-B10 | FR-28 | The latency harness records both arms and per-request hashes. | Run `uv run python -m services.eval.run_latency`. PASS requires exit status 0 and a run file with both connection arms, W=1/2/4/8, p50 and p95 per arm, and per-request chunk hashes. Record the path and the wall-clock duration. |
| AC-B11 | FR-25 | The UI shows the answer, its citations, and every passage. | Start `uv run python apps/web/dev/stub_api.py` and `cd apps/web && API_BASE_URL=http://127.0.0.1:8001 bun run dev`. Open `http://127.0.0.1:3000`. Evidence: save the screenshot to `docs/evidence/ac-b11-answer.png`, save the page text snapshot to `docs/evidence/ac-b11-answer.txt`, and record the `/api/ask` response body the page used. PASS requires five visible items: answer text, model, prompt version, cited-pages list, and each passage's doc, page, score, and used flag. Mark each item pass or fail in the record. |
| AC-B12 | FR-26 | The UI shows the error card and keeps the passages; the proxy reports a stopped API. | With the stub API running, ask a question that contains `error`. Evidence: save `docs/evidence/ac-b12-error.png` and `docs/evidence/ac-b12-error.txt`. PASS requires the error card and the retrieved passages at the same time. Stop the stub API, reload, and save `docs/evidence/ac-b12-502.png` and `docs/evidence/ac-b12-502.txt`. PASS requires an HTTP 502, the response body that names the start command, and the exact message text in the record. |

**Order.** AC-B4 and AC-B6 need no database. AC-B1, AC-B2, AC-B3,
AC-B5, AC-B7, AC-B8, AC-B9, and AC-B10 need the database. AC-B11 and AC-B12
need the web app.

**Exit criteria.** All twelve checks pass, and their actual output is recorded
in `docs/implementation-record.md`. A BLOCKED check leaves the milestone
incomplete and records its restriction. A FAIL is recorded as a failure, not
as a pass.

**Dependency.** Milestone C can start only after AC-B1 to AC-B12 pass.

## 9. Recorded values (not requirements)

These values are recorded in the source documents. They are not targets, and
this draft does not re-measure them.

- Page recall@8 on the dense baseline: 2/30.
- Page recall@40 on the clause index: 16/30.
- `answer_span_f1`: 0.1834 at k=8 (12 answered); 0.7049 in oracle mode (13
  answered).
- Citation sentence support: 0.3208 at k=8; 0.7000 in oracle mode.
- Gold set size: 30 items. It covers 2 of CUAD's 41 clause types.

Source: `README.md`; `docs/progress.md` §3–§6.

## 10. Undefined by the source documents

The two source documents do not define the items below. Each item is a gap that
an approved specification must close.

**Milestones and acceptance**

1. No definition of Milestone A, B, or C in the source documents. This draft
   proposes Milestone A in section 8.1 and Milestone B in section 8.2.
   Milestone C has no definition, and no mapping from letters to steps exists.
2. No acceptance condition for any milestone. No "done when" statement exists.
3. No definition of project completion. No release criterion exists.

**Metric targets**

4. No target or minimum value for any metric. The docs record values but state
   no pass/fail threshold.
5. No required recall, MRR, `answer_span_f1`, or citation-support threshold.
6. No definition of an acceptable citation-support score. D32 in
   `docs/decisions.md` sets 0.5 for one proxy, but the two source documents do
   not state it as a requirement.
7. No target date for the k=40 answer run. The quota reset time is recorded; no
   decision on billing is recorded.
8. No required coverage of CUAD clause types. The docs call 2 of 41 a defect,
   but state no target.
9. No cost target. The cost per question is `TODO`.

**Product and API**

10. No API versioning rule. No deprecation policy.
11. No pagination or maximum response size rule beyond `k <= 60`.
12. No rate limit, quota, or back-pressure requirement on `/ask`.
13. No authentication or authorization requirement. No user model.
14. No privacy, retention, or data-handling requirement for questions or logs.
15. No definition of "grounded" as a quality bar. FR-15 defines only the
   citation-validity check.
16. No refusal policy beyond the system prompt instruction to say what is
   missing.
17. No required HTTP status for invalid input beyond the `k` validation rule.
18. No definition of the supported client set or browser support.

**Performance**

19. No latency target, percentile, or worker count that the system must meet.
    Latency is measured; no bound is stated.
20. No throughput target.
21. No availability or uptime requirement.

**Web UI**

22. No accessibility requirement.
23. No responsive or mobile requirement.
24. No visual design requirement beyond the listed content.
25. No test requirement for the UI.

**Quality process**

26. No test strategy. The repository has no test suite and no test runner.
27. No code-quality gate, lint rule, or type-check requirement in the two
    documents.
28. No review or approval process for changes.
29. No requirement for how a decision is recorded, beyond the existence of
    `docs/decisions.md`.

**Data and operations**

30. No schema migration or versioning policy.
31. No ingestion re-run policy. No rule for when the corpus may change.
32. No backup or recovery requirement.
33. No deployment or hosting requirement.
34. No monitoring or alerting requirement.
35. No requirement for the number of contracts beyond the 50 already fetched.
36. No rule for the alternative chunk windows that `progress` §6 lists as open.

**Source-document defects**

37. `README.md` opening said "no hybrid retrieval, no dashboard", but later
    sections describe hybrid retrieval as the default and a web UI. The opening
    paragraph was stale. Corrected 2026-12-02: it now names hybrid retrieval
    (D19), the clause index (D27), and the web UI.
38. `README.md` said `make eval-oracle` "works — no number yet", but
    `docs/progress.md` records a 20-item oracle run with 13 answered items.
    Corrected 2026-12-02: line 176 now cites 13/20 answered,
    `answer_span_f1` 0.7049 and `answer_citation_correct` 13/20, with the
    committed run `docs/runs/20261129T134037Z-oracle20.json`.
39. `docs/progress.md` (dated 2026-11-30) stated 23 committed run files. The
    count was 26 when this draft was written and is 27 on 2026-12-02 (28
    directory entries, one of which is `docs/runs/README.md`). Corrected
    2026-12-02 to 27. The count is a moving fact and must be recounted, not
    assumed, when it is quoted.
40. The two documents reference decision ids D1–D32. The decisions themselves
    are in `docs/decisions.md`, which is not a source for this draft.

## 11. Approval

This draft is not approved. Do not verify code against it and do not start work
from it until it is approved or corrected.

| Item | Value |
|---|---|
| Approved by | User (chat approval) |
| Approval date | 2026-12-02 |
| Changes requested | None |
| Milestone A approved (section 8.1) | 2026-12-02, as written |
| Milestone A changes requested | None |
| Milestone B approved (section 8.2) | 2026-12-02, with the AC-B8, AC-B11, and AC-B12 evidence revisions |
| Milestone B changes requested | AC-B8 must forbid publishing a stub run; AC-B11 and AC-B12 must name evidence files |
