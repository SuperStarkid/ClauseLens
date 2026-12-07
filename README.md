# ClauseLens

ClauseLens answers questions with cited excerpts and can fill editable templates from your
source documents. The hosted workspace searches the documents in your browser's collection.
See the [workspace guide](docs/hosted-workspace.md) for storage, retention, and deletion.

For informational use only. Seek qualified legal advice before relying on an answer.

See [the latest benchmark results](docs/results.md) for the offline CUAD clause-index
study and the separate workspace checks. The 2/30 recall figure below is the historical
page-window baseline. The hosted workspace uses its own scoped full-text index.

Progress (field-by-field status and what remains: `docs/progress.md`): Step 1 (corpus),
Step 2a (extraction + chunking) and Step 2b (schema, offline
embeddings, dense retrieval) are done. 1659 chunks x 384d vectors are on disk in
`data/embeddings/` (178 s on CPU) and **as of 2026-11-28 the same 1659 chunks are loaded into
Neon Postgres**: pgvector 0.8.7, `embedding vector(384)`, HNSW `vector_cosine_ops` index.
`corpus_meta` records the provenance — `BAAI/bge-small-en-v1.5`, dimension 384, `chunks = 1659`,
`chunk_source = data/chunks/chunks.jsonl` — and the load was verified from the database itself:
1659 rows, 50 distinct `doc_id`, `token_count` 18–512, 0 rows over the ceiling, 0 empty `text`.
Step 3: `services/api/app.py` serves `POST /ask`, which reuses `packages.core.retrieve`
unchanged and returns doc/page/chunk citations. **Generation is wired (2026-11-28)**: with
`GEMINI_API_KEY` in `.env` (the default, `GENERATOR=gemini`) or any OpenAI-compatible endpoint
(`GENERATOR=openai` with `OPENAI_BASE_URL` / `OPENAI_MODEL`, D44), `packages/core/generate.py`
answers from the retrieved passages only
and returns `answer`, `answer_model`, `prompt_version`, `cited_ranks` and `grounded` alongside
the citations. Verified live on 2026-11-28: `/ask` returned a grounded answer with 4 cited
pages (`grounded: true`, `cited_ranks: [1,2,3,4]`, `gemini-3.8-flash`). Retrieval is never
blocked by a missing key or a provider failure: those return the citations plus an
`answer_error` instead of 500. `gemini-2.5-flash` is retired for new keys (it answers 404), so
the default is `gemini-3.8-flash`.
Step 4: `services/eval/` scores a frozen 30-item CUAD gold set through that same retrieval call
and, when a key is present, the same generation call, writing each run to
`services/eval/runs/` (gitignored; published runs are committed under `docs/runs/`). Measured
retrieval baseline (2026-11-28, k=8, 1659 chunks):
**recall@8 = 0.0667 (2/30) page-level**, doc_recall@8 = 0.1333, MRR@8 = 0.0222. The gold
questions name no contract, so that 2/30 splits into a contract-hit half and a page half:
**4/30 found the right contract, 2/4 of those also found the page** (`uv run python -m
services.eval.report docs/runs/20261128T192629Z-full.json`) — identification is the binding
ceiling; both page misses returned the page after the annotated one, and an offline audit
against the PDFs showed the derived pages are correct (one is the continuation page of a clause
split by a page break, the other a different termination article). Exactness is kept on purpose:
counting an adjacent page (`page_or_adjacent@8 = 0.1333`) would credit the wrong-article case too;
the audited continuation-aware figure is 3/30 (D18). The first
answer-correctness run (same day) is **partial and labelled as such**: 12 of 30 items got an
answer (`answer_coverage 0.4`; 10 × 503, 8 × 429), `answer_containment` and
`answer_citation_correct` both 0/30, `grounded` 12/12 among the answers that exist. The free
tier allows **20 generate requests/day** for `gemini-3.8-flash`, so a 30-item answer run does not
fit in one day — use `--limit 10`, enable billing, or split across days. Configuration, the
failure breakdown and every caveat are in `docs/results.md`.

Because that quota is the binding constraint, the eval has two modes (D16): `--mode retrieval`
(the product path, capped by recall) and `--mode oracle` (the gold page handed to the model, so
the generation step is measured on its own). They are reported separately and are never merged.
Successful answers are cached under `services/eval/cache/` (gitignored), keyed on model, prompt
version, system instruction and the exact prompt text, so rerunning a report costs no quota and
editing the prompt cannot serve a stale answer; only successes are cached, and `--no-cache`
bypasses it. A cache read or
write failure is **reported, not swallowed** (`cache.write_errors` + a warning + the path on the
item), so a broken cache cannot quietly re-spend the day's requests. Both modes can be exercised
with no key and no quota at all: `--stub-answer '{"answer":"…","citations":[1]}'` runs a fixed
deterministic model through the real path (its cache entries are keyed to `stub-v1`).

Web UI (`apps/web`, 2026-11-28): a Next.js App Router page with a thin `/api/ask` proxy route —
the UI never re-implements retrieval (D4). It renders the answer with its model and prompt
version, a **Cited pages** list built from `cited_ranks`, and every retrieved passage with doc,
page, score and whether the answer used it. When `answer_error` is set (no key, provider outage,
quota) it says so and still shows the retrieved passages, because those are what a grounded
answer would have come from. The proxy is a passthrough: it relays FastAPI's status and body
unchanged, does **not** re-implement validation (FastAPI stays the single source of those rules,
and the page formats both of its error shapes), and returns a 502 naming the start command when
the API is not running.

Chunks record both `word_pieces` (how the window is cut) and `tokens` (exact bge count). Quote
tokens. No chunk exceeds bge's 512-token limit (`chunks_over_token_ceiling: 0`, checked per chunk),
but retrieval still sees at most 512 tokens per chunk — see `docs/decisions.md` D9/D11.

Smoke-test observation (2 hand-written queries, brute-force cosine offline — **not a metric**):
only 31 of 1659 chunks mention "convenience" at all. The interrogative phrasing *"How can either
party terminate this agreement for convenience?"* ranked the best such chunk #2 but with a median
rank of 170, while the bare phrase *"termination for convenience"* ranked a real clause #1.
Both queries produce similarities clustered around 0.71–0.76, i.e. the ranking signal is weak.
That is a hypothesis, not a result — the frozen gold items must not be used to pick the phrasing,
and they were not: the gold set uses one fixed question per clause type (D8/D14), and its
measured baseline is in `docs/results.md`.

## Data

50 contracts from **CUAD v1** (Contract Understanding Atticus Dataset), fetched as born-digital
PDFs and read with `pdfplumber`.

- Dataset: <https://huggingface.co/datasets/theatticusproject/cuad> (DOI: 10.5281/zenodo.4595826)
- **Licence: CUAD annotations are CC BY 4.0** (<https://creativecommons.org/licenses/by/4.0/>).
  The contracts themselves are public SEC EDGAR filings; as the dataset's own datasheet says,
  the authors *make no representations or warranties regarding the licence status of the
  underlying contracts*. See `docs/decisions.md` (D6).
- Attribution: Hendrycks et al., *CUAD: An Expert-Annotated NLP Dataset for Legal Contract Review*, NeurIPS 2021 Datasets & Benchmarks.

## Setup

```bash
# 1. Python 3.12 environment (pinned in .python-version; uv fetches it if needed)
uv sync                     # base deps: pdfplumber, psycopg, pgvector, dotenv
# later steps add: uv sync --all-groups   (torch for embeddings, Gemini SDK, FastAPI)

# 2. Secrets
cp .env.example .env        # then fill DATABASE_URL and one generation provider:
                            # GEMINI_API_KEY, or GENERATOR=openai with OPENAI_BASE_URL/OPENAI_MODEL
```

```bash
# 3. Eval (no API key needed): freeze the gold set, then score it
uv run python -m datasets.build_gold
uv run python -m services.eval.run_eval --tag full

docs/results.md holds the numbers this produced. Since D27 the default retrieval corpus is the
clause-level index (`chunks_clause`) at k=40; add `--chunk-table chunks` to reproduce any number
published before 2026-11-30, which was measured on the page-window corpus.
```

```bash
# 4. API extras (FastAPI + uvicorn; retrieval needs no torch of its own)
#    `llm` is the Gemini SDK; name every group you need, `uv sync` prunes the others.
uv sync --group api --group embed --group llm
uv run python -m uvicorn services.api.app:app --host 127.0.0.1 --port 8000 --reload

curl -s 127.0.0.1:8000/health
curl -s -X POST 127.0.0.1:8000/ask -H 'content-type: application/json' \
     -d '{"question":"what law governs this agreement?","k":3}'
```

```bash
# 5. Web UI (Next.js App Router). It proxies /api/ask to the FastAPI service, so start the
#    API first; API_BASE_URL overrides http://127.0.0.1:8000 if the API lives elsewhere.
cd apps/web && npm ci && npm run dev          # http://127.0.0.1:3000

# apps/web/dev/stub_api.py answers /ask with a fixed grounded response, so the answer card can
# be checked with no API key or generation quota; a question containing "error" returns the
# answer_error card. Next runs one dev server per app, so stop the real one first.
#   uv run python apps/web/dev/stub_api.py                    # http://127.0.0.1:8001
#   cd apps/web && API_BASE_URL=http://127.0.0.1:8001 npm run dev
```

```bash
# 6. Offline checks (no database, no API key, no network)
uv run python -m unittest discover -s tests -t .   # or: make test

# 7. Milestone B integration checks. `httpx` is in the `test` group:
#    uv sync --group test. The data and UI checks need DATABASE_URL and Node.js;
#    the checks that need neither run now.
uv run python -m unittest discover -s tests_integration -t .   # or: make verify-b
```

Startup loads bge-small-en-v1.5 (~10 s on CPU) before the port opens, so `retrieval_ms` measures
the query rather than a one-off model load (observed warm: 305–352 ms including the Neon round
trip). The model adapter is cached per process, so **restart the API after editing
`GENERATOR`, `GEMINI_API_KEY` / `GEMINI_MODEL` or the `OPENAI_*` variables in `.env`**.

Generation can also be exercised without the API, which prints the answer, the model, token
counts and the cited pages:

```bash
uv run python -m packages.core.generate "what law governs this agreement?" --k 4
uv run python -m packages.core.generate "..." --no-answer   # show the exact prompt, no API call
```

Note: `uv sync --group api` alone **removes** the `embed` and `llm` groups, which breaks query
embedding and generation — always name every group you need.

`make` is not installed on the Windows machine that produced the 2026-11-28 numbers; every
target is a one-line wrapper, so run the `uv run python -m ...` command directly there.

## Make targets

| Target | What it does | Available after |
|---|---|---|
| `make setup` | install base Python deps | now |
| `make fetch` | stage first 50 CUAD PDFs + hash manifest | **Step 1 (done)** |
| `make ingest` | pdfplumber → page-window chunks (`chunks.jsonl`) **and** 160-token clause chunks (`clause-chunks.jsonl`) | **done** — clause corpus added 2026-11-30 (D27) |
| `make embed` | bge-small-en-v1.5 vectors, computed offline, loaded into `chunks` and `chunks_clause` | **done** — 1,659 page chunks + 4,657 clause chunks |
| `make db-init` | create the pgvector schema (idempotent) | **done 2026-11-28** (pgvector 0.8.7) |
| `make retrieve q="..."` | top-40 clause chunks (the D27 default) for one question, with doc/page/score | **works** — smoke test only, not a metric |
| `make gold` | freeze the 30-item gold set from CUAD span annotations, record its hash | **done 2026-11-28** |
| `make eval` | full 30-item pass (retrieval + answers), writes `services/eval/runs/<stamp>-full.json` | **done 2026-11-28** — retrieval baseline in `docs/results.md`; answer run partial (quota) |
| `make eval-oracle` | generation only: the gold page is handed to the model, retrieval bypassed (D16) | **done 2026-11-29** — 13/20 answered, `answer_span_f1` 0.7049, `answer_citation_correct` 13/20 (1.0 among answered); committed run `docs/runs/20261129T134037Z-oracle20.json` |
| `make eval-fast` | 10-item subset; fits the free tier's 20 generate requests/day | **works** — a subset, not a second measurement |
| `make api` / `make web` | FastAPI on :8000 / Next.js on :3000 | **works** — the UI shows the answer, its cited pages and every retrieved passage, and falls back to citations + `answer_error` when generation is unavailable |
| `make dev` | both, API killed when the web server exits | Step 3 |

## Layout

```
apps/web/          Next.js App Router UI + /api/ask proxy route
services/ingest/   pdfplumber extraction and fixed-window chunking
services/api/      FastAPI /ask (same code path the eval runner uses)
services/eval/     eval runner + metrics + run files (prompt: pending generation)
packages/core/     schema, db, embed, retrieve, generate, model adapters
datasets/          frozen eval sets, fetch/build scripts, hash manifest
docs/              decisions, measured results, cost log, committed run files (runs/), notes
```

## Reproducibility rule

Every number in `docs/results.md` must come from a recorded run and carry the date, model name,
prompt version and dataset hash. Unmeasured values are written as `TODO`, never estimated. The
run file itself is committed under `docs/runs/` when a number is published, so a fresh clone can
check the claim instead of trusting it.
