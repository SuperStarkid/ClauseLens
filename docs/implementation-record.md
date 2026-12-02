# Implementation record — ClauseLens

Date: 2026-12-02
Milestones: **A — Offline verification gate** and **B — Dependency-backed verification**
Status: **A complete (8/8), B complete (12/12).**
Specifications: `CLAUSELENS_SPEC.md` sections 8.1 and 8.2, approved 2026-12-02.

This record contains only observed results. Each command below was run on
2026-12-02 in this project. Exit statuses and output are copied from the run.
Milestone A made no database, model provider, or network call. Milestone B used
the local PostgreSQL database and a local stub API, as sections 8.2 and 9 state.

## 1. What was built

| Item | Path | Change |
|---|---|---|
| Offline suite (7 files, 37 tests) | `tests/` | New |
| Test target | `Makefile` | `test` target plus `.PHONY` entry |
| Documented command | `README.md` | Step 6, offline checks |

No runtime module changed. `git diff` for `packages/`, `services/`,
`apps/`, `datasets/`, `pyproject.toml`, and `uv.lock` is empty.

## 2. Acceptance check results

| Id | Command | Exit status | Actual result |
|---|---|---|---|
| AC-A1 | `uv run python -m unittest discover -s tests -t . -v` | 0 | `Ran 37 tests in 0.021s` — `OK` |
| AC-A2 | `DATABASE_URL= GEMINI_API_KEY= uv run python -m unittest discover -s tests -t .` | 0 | `Ran 37 tests in 0.017s` — `OK` |
| AC-A3 | `git diff --exit-code -- pyproject.toml uv.lock` | 0 | No output. No dependency change. |
| AC-A4 | `uv run python -m unittest discover -s tests -t . -v` | 0 | 37 passing test ids. Coverage per function in section 3. |
| AC-A5 | Scratch failing test, then `uv run python -m unittest discover -s tests -t .` | 1 | `FAIL: test_deliberate_failure (tests.test_scratch_failure.ScratchFailure.test_deliberate_failure)`, `AssertionError: 1 != 2`, `Ran 38 tests`, `FAILED (failures=1)`. Scratch file removed. |
| AC-A6 | `uv run python -m unittest tests.test_api -v` | 0 | `Ran 3 tests in 0.001s` — `OK` |
| AC-A7 | `git diff --stat -- packages services apps datasets pyproject.toml uv.lock` | 0 | No output. No runtime change. |
| AC-A8 | Row count in this record | — | 29 FR rows and 3 DR rows. See section 4. |

AC-A2 detail. The suite ran with `DATABASE_URL` and `GEMINI_API_KEY` set to
empty. `tests/__init__.py` replaces `socket.socket` with a subclass whose
constructor raises `NetworkBlocked`, and `socket.create_connection` with a
function that raises. `tests/test_offline.py` asserts that both raise. The suite
passed, so no test opened a socket.

AC-A5 detail. The scratch test was `tests/test_scratch_failure.py` with
`self.assertEqual(1, 2)`. The file was deleted after the run. `ls` confirmed
the file is absent.

AC-A7 detail. `git diff --stat` shows only `Makefile` (5 lines) and `README.md`
(5 lines). `git status --short` shows `tests/` untracked, plus the two documents
`CLAUSELENS_SPEC.md` and `docs/implementation-record.md`. The specification
change is the approval block in section 11 and the status line in section 8.1.
It is not a runtime change.

## 3. Test coverage per in-scope function

| Function | Test module | Passing test count |
|---|---|---|
| `packages.core.generate.parse_model_json` | `tests/test_generate.py` | 7 |
| `packages.core.generate.build_prompt` | `tests/test_generate.py` | 3 |
| `packages.core.generate.generate_answer` (stub path) | `tests/test_generate.py` | 2 |
| `packages.core.retrieve._rrf_order` | `tests/test_retrieve.py` | 3 |
| `packages.core.retrieve._rrf_fuse` | `tests/test_retrieve.py` | 3 |
| `packages.core.db.vector_literal` | `tests/test_db.py` | 2 |
| `packages.core.db._table` | `tests/test_db.py` | 3 |
| `services.eval.regrade_citations.split_sentences` | `tests/test_citations.py` | 6 |
| `services.eval.regrade_citations.verify_run` (aggregation) | `tests/test_citations.py` | 3 |
| `services.api.app.AskResponse` field set | `tests/test_api.py` | 3 |
| Offline network block | `tests/test_offline.py` | 2 |

The `verify_run` tests replace the chunk lookup with a fake and the
cross-encoder with a fake. They assert exact counts: 2 answered items, 3
sentences, 2 supported sentences (`0.6667`), 1 fully supported answer (`0.5`),
5 cited pairs, 2 supported pairs (`0.4`). They also assert that a run with no
answered items reports `None` rates, not zero. The `_rate` helper is covered
through these assertions; it has no separate test.

## 4. Requirement status after Milestones A and B

Verdicts: **PASS (test)** means an automated test covers it. **PASS
(inspection)** means the code or data was read and matches. **PASS (command)**
means a check command exits 0. **FAIL** means the check ran and a stated
condition did not hold. **NOT VERIFIED** means the check needs a dependency that
was not available.

| Id | Verdict | Check that produced it |
|---|---|---|
| FR-1 | PASS (inspection) | `ls data/raw/*.pdf` returns 50; `datasets/manifest.json` exists |
| FR-2 | PASS (inspection) | `services/ingest/extract.py` uses pdfplumber |
| FR-3 | PASS (inspection) | `data/chunks/chunks.jsonl` and `clause-chunks.jsonl` exist with stats files |
| FR-4 | PASS (command) | AC-B1: `embedding` is `vector`, `chunks_embedding_idx` is hnsw with `vector_cosine_ops`, and all three tables exist |
| FR-5 | PASS (command) | AC-B2: `corpus_meta` records both corpora under `chunks.*` and `chunks_clause.*`; the unprefixed keys mirror the page corpus (`chunks=1,659`, source `data/chunks/chunks.jsonl`) |
| FR-6 | PASS (command) | AC-B3: model `BAAI/bge-small-en-v1.5`, `corpus_meta.chunks=1,659` equals the table count, 50 documents, 0 null vectors, 0 chunks over 512 tokens, clause count 4,657 |
| FR-7 | PASS (inspection) | `packages/core/retrieve.py` dense, lexical, hybrid via `_rrf_fuse` |
| FR-8 | PASS (inspection) | `DEFAULT_CHUNK_TABLE="chunks_clause"`, `DEFAULT_K=40` |
| FR-9 | PASS (inspection) | `services/api/app.py` calls `retrieve()`; eval imports the same module |
| FR-10 | PASS (inspection) | `AskRequest.k` uses `ge=1, le=MAX_K`; `MAX_K=60` |
| FR-11 | PASS (inspection + test) | `SYSTEM` prompt restricts the model to passages; stub path tested |
| FR-12 | PASS (test) | `test_stub_answer_filters_invalid_ranks` asserts model and prompt version |
| FR-13 | PASS (inspection) | `Citation` model built from hits in `app.py`, never from model text |
| FR-14 | PASS (test) | `test_stub_answer_filters_invalid_ranks` asserts `[2,2,9,0]` becomes `[2]` |
| FR-15 | PASS (test) | `test_stub_answer_filters_invalid_ranks` asserts `grounded` is true |
| FR-16 | PASS (test) | AC-B4: `tests_integration/test_ask_degraded.py` covers a missing model and a provider failure; both return 200 with citations and `answer_error` |
| FR-17 | PASS (inspection) | `AskResponse` has `retrieval_ms` and `generation_ms` |
| FR-18 | PASS (command) | AC-B5: retrieval and oracle stub runs both exit 0 and write complete run files |
| FR-19 | PASS (inspection) | `services/eval/run_eval.py` has retrieval and oracle modes, reported separately |
| FR-20 | PASS (command) | AC-B6: `uv run python -m services.eval.check_gold` exits 0 with 30 items and sha256 `78995446d50c...` |
| FR-21 | PASS (command) | AC-B7: second run had 2 cache hits; a malformed entry reported 1 read error; a blocked cache directory reported 2 write errors. Each run completed |
| FR-22 | PASS (test) | `StubModel` is the model in the generation and contract tests |
| FR-23 | PASS (command) | AC-B8: a committed real run has all required fields; the stub run is `stub-v1` and is not in `docs/runs/`; no `docs/runs/` file has a stub model |
| FR-24 | PASS (inspection) | `apps/web/app/api/ask/route.ts` and `page.tsx` exist |
| FR-25 | PASS (manual UI) | AC-B11: the page renders the answer, cited pages, and each passage's doc, page, score, tokens, and cited flag |
| FR-26 | PASS (manual UI) | AC-B12: the error card names the generation error and keeps the passages; the proxy returns 502 and the page names the start command |
| FR-27 | PASS (command) | AC-B9: pool present by default and `None` with `CLAUSELENS_DB_POOL=0`; `/health` returned 200 both times |
| FR-28 | PASS (command) | AC-B10: 24 requests across both arms and W=1/2/4/8, p50/p95 recorded, 0/24 differing chunk sets |
| FR-29 | PASS (test) | `test_citations.py` covers `split_sentences` and the support rates |
| DR-1 | PASS (inspection) | `README.md` Data section names CUAD v1, the URL, DOI, and CC BY 4.0 |
| DR-2 | PASS (inspection) | `README.md` states the contracts are SEC EDGAR filings and gives the warranty disclaimer |
| DR-3 | PASS (inspection) | `README.md` gives the Hendrycks et al. citation |

## 5. Review changes (2026-12-02)

A review of the new files found two fragility risks and one redundancy. All
three were fixed, and the suite was rerun.

1. **Socket patch.** The first version replaced `socket.socket` with a plain
   function. Any library imported later that subclasses or checks
   `socket.socket` would break. The patch is now a subclass of the real socket
   whose constructor raises. `ssl` still subclasses it correctly after the
   patch (`issubclass(ssl.SSLSocket, socket.socket)` is `True`).
2. **Cross-encoder stub.** The first version left a fake
   `sentence_transformers` in `sys.modules` for the rest of the process. The
   stub is now installed only while `regrade_citations` imports, with
   `mock.patch.dict`, and the real module is restored after the import.
3. **Redundant tests.** The three `_rate` tests repeated assertions that the
   `verify_run` tests already make. They were removed, so the suite has 37
   tests instead of 40.

Order check. Each module was run alone (`tests.test_citations`,
`tests.test_offline`, `tests.test_api`) and all passed. The six modules were
also run in reverse order and all 37 passed. The suite does not depend on
module order.

## 6. Limitations

- All 29 functional requirements and 3 data requirements have a recorded
  result. Section 9 records the commands, exit statuses, and UI evidence.
- The suite covers pure logic only. It does not test SQL, retrieval quality, or
  model output.
- The suite does not prove that the published numbers in `docs/results.md` are
  correct. It locks the code paths that produce them.
- The socket guard covers Python-level socket use. `psycopg` connects through
  libpq at C level, which the patch does not intercept. The suite never
  connects, so this does not affect the result.
- `make` is not installed on this host. The `test` target was added to the
  `Makefile`, but `make test` was not executed. The equivalent `uv run python -m
  unittest discover -s tests -t .` command was executed.

## 7. Restriction

None. Milestone A used no external service, no quota, and no network.

## 8. Next milestone

Milestone B is complete; its results are in section 9. Milestone C has no
definition. `CLAUSELENS_SPEC.md` section 10 item 1 records that gap.

## 9. Milestone B — complete (2026-12-02)

Spec: `CLAUSELENS_SPEC.md` section 8.2, approved 2026-12-02 after the AC-B8,
AC-B11, and AC-B12 revisions. Status: **COMPLETE. All 12 checks pass.**

### 9.1 Checks run

| Id | Req | Command | Exit | Result |
|---|---|---|---|---|
| AC-B1 | FR-4 | `uv run python -m tests_integration.verify_schema` | 0 | PASS: `embedding` type `vector`; index is hnsw and uses `vector_cosine_ops`; `chunks`, `chunks_clause`, `corpus_meta` present. |
| AC-B2 | FR-5 | `uv run python -m tests_integration.verify_schema` | 0 | PASS: `corpus_meta.chunks = 1,659` equals the `chunks` table; model, dimension 384, and `chunk_source` all pass. `chunks_clause.*` records the clause corpus separately. |
| AC-B3 | FR-6 | `uv run python -m tests_integration.verify_schema` | 0 | PASS: model `BAAI/bge-small-en-v1.5`, `corpus_meta.chunks = 1,659`, 50 documents, 0 null vectors, 0 chunks over 512 tokens; clause count 4,657. |
| AC-B4 | FR-16 | `uv run python -m unittest tests_integration.test_ask_degraded -v` | 0 | `Ran 3 tests in 0.048s` — `OK`. External connections are blocked and asserted; missing model and provider failure each return 200 with 2 citations and `answer_error`. |
| AC-B5 | FR-18 | `uv run python -m services.eval.run_eval --limit 2 --stub-answer ... --tag milestone-b`; same with `--mode oracle` | 0; 0 | Retrieval run: k=40, `chunk_table=chunks_clause`, 2 items, 2 answered, file `20261202T125806Z-milestone-b.json`. Oracle run: 2 items, 2 answered, file `20261202T125812Z-milestone-b-oracle.json`. Stub runs; not measurements. |
| AC-B6 | FR-20 | `uv run python -m services.eval.check_gold` | 0 | `gold set OK: 30 items, sha256 78995446d50c...`; `--json` returned `count: 30`, `manifest_count: 30`. |
| AC-B7 | FR-21 | second identical run; malformed entry; blocked cache directory | 0; 0; 0 | Second run: `2 hit(s), 0 miss(es)`. Malformed entry: `1 read error(s)`, warning printed, run completed. Blocked directory: `2 write error(s)`, warning printed, run completed. Cache directory restored after the test. |
| AC-B8 | FR-23 | inspect `docs/runs/20261130T123335Z-clause40-answers.json`, the stub run, and every `docs/runs/` file | 0 | Check A: `generation.model=gemini-3.8-flash`, `prompt_version=v1`, `mode=retrieval`, `k=40`, gold sha256 `78995446d50c...`, 20 items. Check B: stub run model `stub-v1`, path not under `docs`. Check C: 0 `docs/runs/` files with a stub model. |
| AC-B9 | FR-27 | `TestClient` lifespan with `CLAUSELENS_DB_POOL=1`, then `0` | 0 | `pool_enabled: True health: 200`; `pool_disabled: True health: 200`. |
| AC-B10 | FR-28 | `uv run python -m services.eval.run_latency --limit 3 --reps 1 --workers 1,2,4,8 --tag milestone-b` | 0 | 24 requests, wall 154.1 s, both arms, p50/p95 at W=1/2/4/8, 0 errors, 0/24 differing chunk sets. File `20261202T130533Z-milestone-b.json`. This is a harness check, not a latency measurement. |
| AC-B11 | FR-25 | stub API on `127.0.0.1:8001`; `API_BASE_URL=http://127.0.0.1:8001 bun run dev`; ask the default question at `127.0.0.1:3000` | n/a (browser) | PASS: answer head `grounded`, `stub-v1 · prompt v1 · 41.2 s`; cited pages `[1] Neurobopharmaceuticalsinc p6` and `[3] Conformisinc p23`; passages 1–3 each show doc, page, score, and token count, and passages 1 and 3 carry `cited`. Evidence: `docs/evidence/ac-b11-answer.png`, `ac-b11-answer.txt`, `ac-b11-response.json`. |
| AC-B12 | FR-26 | same server; ask a question that contains `error`; then restart the app with `API_BASE_URL=http://127.0.0.1:8011`, which has no listener | n/a (browser) | PASS: `No answer generated.` card names the stub generation error and keeps the three passages; after the restart `Request failed.` card shows the 502 detail and the `uvicorn` start command. Evidence: `docs/evidence/ac-b12-error.png`, `ac-b12-error.txt`, `ac-b12-502.png`, `ac-b12-502.txt`, `ac-b12-502.json`. |

### 9.2 Deviation in AC-B12

The stub API process did not stop. The process tool reported success, but the
Python child stayed bound to port 8001. The listener was not killed by name,
and `netstat` was refused on this host, so no PID was available for it.
AC-B12 therefore started the app again with `API_BASE_URL` set to
`http://127.0.0.1:8011`, a closed port. This is the same branch in
`apps/web/app/api/ask/route.ts`: the upstream `fetch` throws, and the route
returns the 502 with the start command. The restriction is recorded here and
in section 9.5.

### 9.3 Changes in this step

- `tests_integration/` package with the AC-B4 tests and the AC-B1 to AC-B3
  schema verifier.
- AC-B4 blocks external connections and asserts the block. Loopback stays open
  because asyncio's Windows event loop builds a self-pipe over a loopback TCP
  connection. The block is installed per test and restored after it.
- `pyproject.toml`: `httpx>=0.29.0` added to the `test` dependency group, because
  `TestClient` needs it. `uv.lock` was updated by `uv add`.
- `Makefile`: `verify-b` target.
- `README.md`: step 7.
- `packages/core/db.py`: `set_corpus_meta` writes `<table>.<key>` for each
  corpus, and the page corpus also writes the unprefixed keys. The clause load
  no longer overwrites the page record.
- `packages/core/embed.py`: `load_into_postgres` uses `set_corpus_meta`; the new
  `--sync-meta` flag repairs provenance from a `meta.json` without embedding.
  Two `--sync-meta` runs repaired the live database before the AC-B2 and AC-B3
  re-runs.

### 9.4 AC-B8 result

PASS. Check A used `docs/runs/20261130T123335Z-clause40-answers.json`, a real
run with `generation.model=gemini-3.8-flash`, `prompt_version=v1`,
`mode=retrieval`, `k=40`, the gold hash, and 20 items. Check B found the stub
run at `services/eval/runs/20261202T125913Z-milestone-b.json` with model
`stub-v1`, outside `docs/runs/`. Check C found no `docs/runs/*.json` file with a
model name that contains `stub`.

### 9.5 Findings

1. **FR-5 and FR-6 were fixed.** `db.set_corpus_meta` now writes `<table>.<key>`
   for each corpus, and the page corpus also writes the unprefixed keys. The
   clause load can no longer overwrite the page record. `embed --sync-meta`
   repaired the live database from both `meta.json` artifacts, and AC-B2 and
   AC-B3 now pass.
2. **AC-B7 mixed read and write failures.** A malformed entry produces
   `load_errors`, not `write_errors`. Both failure modes were tested: the run
   reports each and completes. The cache directory was restored after the test.
3. **AC-B2 and AC-B3 first failed, then passed after the fix.** The first run
   showed that the provenance was incomplete. That is a real requirement gap,
   not a retrieval defect, and the clause corpus was not affected.
4. **AC-B12 used a closed port, not a stopped process.** The stub API child
   survived the stop command, and no PID was available to kill it directly.
   The app was restarted against port 8011, which has no listener, to reach the
   same 502 branch. This is a deviation from the check's wording and is
   recorded as such.

## 10. Offline test for per-corpus provenance (2026-12-02)

`tests/test_db.py` has a new `CorpusMetaTests` class. It calls
`db.set_corpus_meta` against a fake connection that records the upserts in a
dict, so the test needs no database and no network.

| Test | What it asserts |
|---|---|
| `test_page_then_clause_keeps_both` | Write page, then clause: both `chunks.*` and `chunks_clause.*` hold their own values, and the unprefixed keys equal the page values |
| `test_clause_then_page_keeps_both` | The same final state when the clause is written first |
| `test_clause_writes_no_unprefixed_keys` | A clause-only write creates only `chunks_clause.*` keys |
| `test_unknown_table_raises` | An unlisted table raises `ValueError` and writes nothing |

Commands and results:

- `uv run python -m unittest tests.test_db -v` → exit 0, `Ran 9 tests`, `OK`.
- `uv run python -m unittest discover -s tests -t .` → exit 0, `Ran 41 tests in
  0.018s`, `OK`.

The 37-test runs in sections 2 and 5 are the Milestone A record and are
unchanged. The suite now has 41 tests.

The fake connection checks that each statement targets `corpus_meta` and records
the key/value pairs, but it runs no SQL. The `ON CONFLICT` behaviour and the real
table write are covered only by the live AC-B2 and AC-B3 checks. On the pre-fix
code, `test_page_then_clause_keeps_both` fails, because the clause write replaces
`chunks`.
