# ClauseLens entry points. Run from the repo root on Windows Git Bash / macOS / Linux.
# Targets that need files from a later step will fail until that step is built.

PY := uv run python
RUN ?= docs/runs/20261128T192629Z-full.json

.PHONY: setup setup-all fetch ingest embed db-init retrieve gold test verify-b eval eval-oracle eval-fast report audit dev api web clean check-gold compare compare-answers eval-two-stage regrade regrade-citations eval-drill eval-rerank compare-arms eval-depth eval-clause latency api-latency

setup:            ## base deps only (fetch + ingest + retrieval); no torch yet
	uv sync

setup-all:        ## every group: embeddings, model adapters, api server
	uv sync --all-groups

fetch:            ## stage the first 50 CUAD contracts as PDFs in data/raw/
	$(PY) datasets/fetch_cuad.py --limit 50

ingest:           ## pdfplumber -> page-window chunks, then clause-window chunks (D27)
	$(PY) -m services.ingest.ingest
	$(PY) -m services.ingest.ingest --max-tokens 160 --overlap 40 --out clause-chunks.jsonl

embed:            ## bge-small-en-v1.5 embeddings computed offline, written to Postgres
	$(PY) -m packages.core.embed
	$(PY) -m packages.core.embed --chunks data/chunks/clause-chunks.jsonl --out-dir data/embeddings/clause --table chunks_clause

db-init:          ## create the pgvector schema (idempotent); needs DATABASE_URL
	$(PY) -m packages.core.db --init

retrieve:         ## top-k chunks for one question: make retrieve q="..."
	$(PY) -m packages.core.retrieve "$(q)" --debug

gold:             ## freeze datasets/gold-extractive.jsonl from CUAD span annotations (hashes it)
	$(PY) -m datasets.build_gold

test:             ## offline unittest suite: no database, no key, no network
	$(PY) -m unittest discover -s tests -t .

verify-b:         ## Milestone B integration checks (data checks need DATABASE_URL)
	$(PY) -m unittest discover -s tests_integration -t .

eval:             ## full 30-item pass: retrieval + answers (the product number)
	$(PY) -m services.eval.run_eval --tag full

eval-oracle:      ## generation only: gold page handed to the model, retrieval bypassed
	$(PY) -m services.eval.run_eval --mode oracle --tag oracle

eval-fast:        ## 10-item subset; fits the free tier's 20 generate requests/day
	$(PY) -m services.eval.run_eval --limit 10 --tag fast

report:           ## contract-hit vs clause-page split of a run file: make report RUN=docs/runs/x.json
	$(PY) -m services.eval.report $(RUN)

audit:            ## offline: is each page miss a wrong derived page or a continuation page?
	$(PY) -m services.eval.audit_pages --run $(RUN)

check-gold:       ## offline: verify datasets/gold-extractive.jsonl matches manifest hash + count
	$(PY) -m services.eval.check_gold

compare:          ## compare two runs (McNemar + bootstrap): make compare A=... B=...
	$(PY) -m services.eval.compare_runs $(A) $(B)

eval-two-stage:   ## contract-identification stage first: make eval-two-stage N=20
	$(PY) -m services.eval.run_eval --candidate-docs $(N) --tag two-stage-$(N)

regrade:          ## re-grade stored answers with the current answer metrics: make regrade RUN=docs/runs/x.json
	$(PY) -m services.eval.regrade_answers $(RUN)

eval-drill:       ## per-contract drill-down at a slot budget (D23): make eval-drill N=20 C=3
	$(PY) -m services.eval.run_drilldown --candidate-docs $(N) --per-contract $(C) --tag drill$(N)x$(C)

compare-answers:  ## paired answer comparison of two runs: make compare-answers A=... B=...
	$(PY) -m services.eval.compare_answers $(A) $(B)

eval-depth:       ## retrieval-depth curve 20..60 at a fixed 60-deep fusion, no quota (D26)
	$(PY) -m services.eval.run_eval --pool-depth 60 --k 60 --ks 8,20,30,40,50,60 --no-generate --tag depth60

eval-clause:      ## same curve on the clause-level index, no quota (D27)
	$(PY) -m services.eval.run_eval --chunk-table chunks_clause --pool-depth 60 --k 60 --ks 8,20,30,40,50,60 --no-generate --tag clause60

eval-rerank:      ## cross-encoder rerank of the hybrid pool, no quota (D25); one run covers k=8 and k=20
	$(PY) -m services.eval.run_eval --rerank --k 20 --no-generate --tag rerank20

latency:          ## retrieval p50/p95 at clause k=40 under 1/2/4/8 workers, no quota (D29)
	$(PY) -m services.eval.run_latency

api-latency:      ## /ask over HTTP at W=1/2/4/8, pool vs no-pool, no generation (D31)
	$(PY) -m services.eval.run_api_latency

regrade-citations: ## cross-encoder citation faithfulness on the stored answer runs (D32)
	$(PY) -m services.eval.regrade_citations docs/runs/20261128T195209Z-answers.json docs/runs/20261129T133715Z-oracle20.json

compare-arms:     ## reranked run vs its own baseline arm: make compare-arms A=docs/runs/x.json K=8
	$(PY) -m services.eval.compare_runs --arm-baseline $(A) --k $(or $(K),8)

api:              ## FastAPI on 127.0.0.1:8000 (retrieval + generation)
	$(PY) -m uvicorn services.api.app:app --host 127.0.0.1 --port 8000 --reload

web:              ## Next.js dev server on 127.0.0.1:3000
	cd apps/web && bun run dev

dev:              ## both of the above; the API is killed when the web server exits
	@$(PY) -m uvicorn services.api.app:app --host 127.0.0.1 --port 8000 & \
	API_PID=$$!; \
	trap 'kill $$API_PID 2>/dev/null || true' EXIT INT TERM; \
	cd apps/web && bun run dev

clean:            ## remove derived data and eval runs (keeps data/raw)
	rm -rf data/chunks services/eval/runs .venv apps/web/.next
