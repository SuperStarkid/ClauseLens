# Decision log

One entry per decision that would be expensive to reverse or that a reader might
reasonably question. Dates are ISO. Anything unverified is flagged as unverified —
not asserted.

---

## D1 — Generation provider: Google Gemini API, free tier
**2026-11-28.** Chosen by the project owner between Gemini free tier, Groq free tier and
local Ollama. Rationale: no card required, documented free tier, and structured JSON output
matters because the answer format is JSON-with-citations. Cost: free tier may use submitted
prompts to improve products — acceptable here because CUAD contracts are already public
EDGAR filings, and revisited before any non-public contract is ever used.
Sits behind `packages/core/models/base.py` so swapping provider is one file.
**Unverified:** current RPM/RPD/token limits. Check <https://ai.google.dev/gemini-api/docs/pricing>
before a long eval run and record what you observed in `docs/cost-log.md`.
**Measured 2026-11-28:** free tier on `gemini-3.8-flash` allows **20 generate requests/day**
(the 429 body names `generate_content_free_tier_requests, limit: 20`), so a 30-item answer eval
does not fit in one day; the 10-item subset does. Latency was 7–118 s per answer (median 64 s),
which is a real product problem, not just an eval one. Numbers in `docs/results.md`.
**Updated 2026-11-28:** a real key was added and `gemini-2.5-flash` answered `404 NOT_FOUND` —
*"This model is no longer available to new users. Please update your code to use
models/gemini-3.8-flash"*. The default and `.env.example` now use `gemini-3.8-flash`, which is
the model every answer-correctness number in `docs/results.md` was produced with. The 404 was
surfaced as a `ModelError` (not a crash), which is why the swap was a one-line change.

## D2 — Database: Neon free tier, Postgres + pgvector
**2026-11-28.** Chosen over Supabase and local Docker. Rationale: no Docker/psql on this
machine, zero install, and it matches the eventual deployed shape so Week 2+ does not migrate.
Connection string lives in `.env` only (`DATABASE_URL`).
**Unverified:** free-tier storage/compute limits and idle-suspend behaviour. Check
<https://neon.com/pricing>; the first query after idle is expected to be slow.

## D3 — Python 3.12, not the system 3.14
**2026-11-28.** Machine has 3.14.6 as system Python; uv already has 3.12.15. Pinned in
`.python-version` because ML wheels lag new interpreter releases and a failed wheel build
mid-project is a bad trade. Not a claim that any specific package is broken on 3.14 —
if you want 3.14, test `uv sync --all-groups` first.

## D4 — One code path for UI and eval (FastAPI service)
**2026-11-28.** Retrieval and generation live in Python (`packages/core`). The Next.js route
handler `apps/web/src/app/api/ask/route.ts` proxies to FastAPI rather than re-implementing
retrieval in TypeScript. Reason: otherwise the eval harness measures code the UI never runs,
and every published number becomes a lie about the product.

## D5 — Chunking: naive fixed windows (parameters live in D9)
**2026-11-28.** Deliberately naive, per scope: contiguous fixed-size windows with no clause
awareness. Clause-aware chunking is Week 2+ work and will be compared against this baseline,
which is the point of building the baseline first.

The window's actual parameters — 510-token budget, 50-token overlap, 50-word-piece floor with a
single-chunk-page exemption — are recorded **once, in D9**. This entry deliberately does not
repeat them: an earlier version of it said "~500-token windows" while D9 measured the real
window at ~677 tokens, and the two entries contradicted each other. One number, one home.

## D6 — CUAD licence status
**2026-11-28.** CUAD v1 is licensed **CC BY 4.0** — stated by The Atticus Project
(<https://www.atticusprojectai.org/cuad/>), on the HF dataset card, and on the Zenodo record
(DOI 10.5281/zenodo.4595826). The dataset's datasheet adds: *"we make no representations or
warranties regarding the license status of the underlying contracts, which are publicly
available and downloadable from EDGAR."* So: our annotations/labels are CC BY 4.0 with
attribution; the contracts are public filings that Atticus does not license to us. Attribution
is in `README.md`. Do not represent this repo as licensing the contracts.

## D7 — `expected_page` is derived, not given (affects Step 4)
**2026-11-28.** CUAD's SQuAD-style labels carry character offsets into contract text but **no
page numbers**. `expected_page` must therefore be computed by locating each gold answer's text
inside our own pdfplumber page text. Ambiguous or unmatched items (hyphenation, repeated
boilerplate, multi-page clauses) are reported as a located/unlocated count in the manifest
rather than silently dropped. This is the most likely place for a baseline recall number to be
quietly wrong, so it gets an explicit report line in `docs/results.md`.

## D8 — Eval set is frozen and separate from prompt development
**2026-11-28.** `datasets/gold-extractive.jsonl` (30 items, governing law + termination for
convenience only) is frozen at build time and hashed in `datasets/manifest.json`. Prompt work
uses `datasets/dev-questions.jsonl`, deliberately disjoint from the 30. No gold item is read
while editing `services/eval/prompts.py`.

## D9 — Chunk window: 510-token budget, 50-token overlap, 50-word-piece floor
**2026-11-28, revised twice: first with measured token counts, then cut in tokens instead of
words.** This entry is the single home for the window parameters (D5 defers to it).

`services/ingest/chunk.py` encodes each page once with the real bge tokenizer, maps tokens onto
whitespace words, and cuts windows that fit `max_tokens - 2` = **510** (the 2 reserves
[CLS]/[SEP]). Every chunk's token count is re-measured after the cut and an oversized chunk
**raises** instead of being written, so the ceiling is enforced rather than hoped for. Windows
never cross a page boundary, so `page` in a citation stays exact (cost: a clause split by a page
break is cut in half). A page that produced exactly one window is **exempt from the floor**, so a
short page is never deleted from the index.

Measured runs, 2026-11-28 (`python -m services.ingest.ingest`), 50 documents, 1025 pages, 0 pages
without a text layer:

| metric | word-piece windows (rejected) | token-budget windows (current) |
|---|---|---|
| chunks before floor | 1356 | 1698 |
| chunks kept | 1283 | 1659 |
| chunks dropped | 73 | 39 |
| pages left with no chunk | **73** | **0** |
| chunks over 512 tokens | 650 | **0** |
| tokens never embedded | 76,986 (13.3%) | **0** |
| tokens median / max | 519 / 919 | 417 / 512 |
| tokens total | 580,889 | 594,253 |
| tokens per word piece | 1.354 | 1.356 |

These are corpus statistics, **not eval metrics** — never quote them as results.

The 39 dropped chunks are all trailing windows on pages that produced another chunk, and each one
shares at least 50 tokens with the window before it, so the unique text they remove is small but
**not zero**. If that matters, lower `--min` (or set it to 0) and re-run — it is one flag.

## D10 — Extracted text is not clean; comparisons must normalise
**2026-11-28.** Extracted contract text contains stray Unicode from the original PDF font
encodings — e.g. `U+037E` (GREEK QUESTION MARK) where a semicolon belongs. Anything that
compares answer text (`expected_text` vs. chunk text, answer-correctness checks) must fold
Unicode (NFKC) and normalise punctuation first, otherwise recall/correctness will be
understated for reasons unrelated to retrieval quality. Same issue makes Windows `cp1252`
console printing crash on such text — set `PYTHONIOENCODING=utf-8` when printing corpus text.

## D11 — Chunks were bigger than the embedder could read (resolved 2026-11-28)
**Problem.** bge-small-en-v1.5 has `max_position_embeddings: 512`, verified against
`BAAI/bge-small-en-v1.5/config.json` rather than assumed. With word-piece windows the median
chunk was 519 tokens and **650 of 1283 chunks (max 919) exceeded the limit**, so the embedder
silently truncated them: **76,986 tokens, 13.3% of all chunk text, was never embedded.**

**Resolution.** Windows are now cut in tokens and every chunk is re-encoded after cutting, so
`chunks_over_token_ceiling` is **0** and `tokens_never_embedded` is **0** (before/after table in
D9). Checked independently by re-encoding a random sample of stored chunks straight out of
`chunks.jsonl`, not by trusting the ingest run's own report.

**Still true, and not a bug to forget:** retrieval sees at most 512 tokens per chunk by
construction, and what does not fit is cut at page boundaries, not clause boundaries.

## D12 — Query and chunk embeddings are deliberately asymmetric
**2026-11-28.** Chunks are embedded as plain passage text. Questions are embedded with bge's
documented retrieval instruction (`"Represent this sentence for searching relevant passages: "`)
prefixed, in `packages/core/retrieve.py` only. This is the model's intended short-query-to-passage
usage, not a retrieval trick: dropping the prefix degrades bge v1.5 on exactly this task.
Consequence to state honestly: the asymmetry lives in one constant (`QUERY_PREFIX`), so an
ablation is one line -- and the eval set must never be used to tune it (D8).

## D13 — Cosine distance, HNSW, and truncate-then-reload
**2026-11-28.** Vectors are L2-normalised in `embed.py` and the index is
`hnsw (embedding vector_cosine_ops)`, so scores are plain cosine similarity and an
inner-product index would give the same ranking. HNSW is approximate; at 1659 rows it is
effectively exact, and `top-k = 8` keeps recall high. `replace_chunks` **truncates and
reloads** rather than upserting: a partial load would leave vectors from two models in one
index and silently corrupt every score, which is worse than a failed load. The embedder owns
the whole table; `corpus_meta` records which model and chunking produced it.

## D14 — Eval metrics fixed before the first measured run
**2026-11-28.** Written here *before* `services/eval/run_eval.py` produced any number, because a
metric defined after seeing the result is a choice, not a measurement.

- **page_rank** — 1-based rank of the first retrieved chunk whose `doc_id` **and** `page` both
equal the gold item's; `None` if no such chunk is in the returned list.
- **recall@k** — share of gold items with `page_rank <= k`. Page-level, not document-level:
the product cites a page, so the page is the unit.
- **MRR@k** — mean of `1/page_rank`, counting items not in the top k as 0.
- **doc_recall@k** — share of items with a chunk from the right document anywhere in the top k,
ignoring page. Reported because a page miss with a document hit usually means the derived
`expected_page` (D7) is at fault, not the ranking.

The gold set is 30 items over two clause types (governing law, termination for convenience),
round-robin in manifest order, frozen and hashed; the runner refuses to run when the hash no
longer matches the manifest. Gold items come from the span annotations in `CUAD_v1.json` (the
CSV's short answers — "Delaware", "Yes" — cannot be located on a page) and `expected_page` is
derived by locating a normalised prefix of the span on exactly one page of our own pdfplumber
text; ambiguous or unmatched spans would be counted in the manifest, not dropped silently (0
occurred on this corpus). Answer correctness is **not** measured: generation is not wired yet,
so it is recorded as unmeasured rather than approximated by a rule.

## D15 — Generation contract: passages-only, JSON citations, validated ranks
**2026-11-28.** `packages/core/generate.py` (prompt `v1`) sends the model **only** the retrieved
passages, numbered `[1]..[k]` with `doc_id` and `page`, and asks for
`{"answer": "...", "citations": [passage numbers]}` with `temperature=0` and
`response_mime_type="application/json"`. The ranks are validated against the passages that were
actually sent: out-of-range numbers are dropped, duplicates collapsed, and `grounded` is true
only when at least one valid rank survives. Citation objects returned to clients are built from
our own retrieval rows, never from model text, so a hallucinated chunk id cannot become a
citation — but `grounded` means "cited a retrieved passage", **not** "cited passage supports the
claim". Nothing here semantically verifies the answer.

Why the provider sits behind `packages/core/models/base.py`: one protocol (`generate()`), one
vendor import (`models/gemini.py`), so an ablation or a provider swap does not touch the API or
the eval (D4). The adapter is cached per process, so a key/model change needs an API restart —
stated in the README rather than silently re-reading env per request.

Failure behaviour: a missing key or a provider/parse failure leaves retrieval intact and returns
`answer: null` with `answer_error`; it is not a 500, because the citations are still a valid
answer to the retrieval half of the question.

**Answer correctness, as measured (and not more):** `answer_containment` is strict verbatim
containment of the normalised CUAD span in the normalised answer, and `answer_citation_correct`
checks the cited page. Both are cheap, reproducible and weak: a correct paraphrase scores 0 on
the first, and the second says nothing about whether the cited page supports the sentence. They
are published as a floor with that sentence attached, and the frozen gold set is never used to
tune the prompt (D8).

Both rates are computed over **all** gold items: an item that produced no answer (provider
outage, quota) counts as not correct, and `answer_coverage` is published beside them so a
failure-heavy run cannot look like a clean one. `grounded` is the exception — it is a property
of the answers that exist, so it is computed over answered items only and labelled that way.

## D16 — Two eval modes, reported separately; answers cached per prompt
**2026-11-28.** The 2026-11-28 answer run reported `answer_containment = 0` and
`answer_citation_correct = 0`, but retrieval recall@8 was 6.7%, so those rates described the
retriever far more than the generator. Conflating the two makes the answer metrics
uninterpretable and invites tuning the wrong step.

`services/eval/run_eval.py` now has two modes that are **never averaged together**:

- `--mode retrieval` (default) — the product path: question → top-k chunks → answer. Its answer
  rates are capped by retrieval and are published as the end-to-end number.
- `--mode oracle` — generation only: retrieval is bypassed and the model receives **every chunk
  on the gold page** (`db.page_chunks`, ordered by `chunk_index`), through the same prompt `v1`
  and the same model. Retrieval metrics are deliberately not computed in this mode (recall/MRR
  would be 1.0 by construction). A low oracle rate means the prompt/answer path is at fault; a
  high oracle rate next to a low retrieval-mode rate means retrieval is.

Oracle rows carry `context_chunks` and `context_ms`; they have no `page_rank`/`doc_rank`, and the
run file records `mode` and `context` so a number can never be quoted under the wrong mode.

**Answer cache.** The measured free-tier limit is 20 generate requests/day (D1), so re-running a
report or a metric must not re-spend quota. Each successful answer is cached under
`services/eval/cache/answers/<key>.json` (gitignored), keyed by sha256 over the model name, the
prompt version, the **system instruction** and the **exact prompt text** — question, passages,
labels. Change any of those and the key changes, so a stale answer cannot be scored as a new one.
The system instruction is in the key because `SYSTEM` can be edited without bumping
`PROMPT_VERSION`; leaving it out would have served old answers to a new prompt. Only successes are cached:
a 429/503 is a "try again later", and caching it would make one quota day permanent. `--no-cache`
bypasses the cache; the run file records `cache.hits` / `cache.misses` so a run that reused old
answers says so.

**A broken cache must be loud.** `services/eval/cache.py` raises `CacheError` on read/write
failure instead of logging and continuing: a cache that silently fails to write is
indistinguishable from one that works, and the next run quietly spends the day's 20 requests
again. The runner keeps the answers it already has (they were paid for), records
`cache.load_errors` / `cache.write_errors` and the failing path on the item, prints a warning,
and writes the counts into the run file. A missing entry is still an ordinary miss; only an
entry that exists and cannot be read is an error.

**Verifying without quota.** `--stub-answer '<json>'` swaps in `packages/core/models/stub.py`,
which returns a fixed JSON reply and names itself `stub-v1`. It exercises the real path (gold
item → oracle context → prompt → JSON parsing → citation validation → cache) with no key and no
API call, and its cache entries are keyed to `stub-v1` so they can never be served to a real
model. Two identical oracle runs over 2 gold items were measured with it: 2 misses then 2 hits.
Stub runs are harness proofs, not results, and must never be quoted as answer quality.

---

## D17 — Split recall into contract hit and clause-page-given-contract
**2026-11-28.** Added **after** the first measured run, because one number was carrying two
failures: the gold questions name no contract ("What law governs this agreement?" is asked 15
times against 15 documents), so an item must pick the right agreement out of 50 before its page
can possibly be in the top k. Re-derived from the committed run file, with no second retrieval
and no quota spent (`uv run python -m services.eval.report docs/runs/20261128T192629Z-full.json`):
contract hit@8 = **4/30**, clause page@8 = **2/30**, and **2/4** of the identified items also hit
the page. Page recall is therefore capped at 0.1333 for this eval however good within-contract
ranking is; identification is the binding constraint, and governing law is its worst case
(1/15 contract hits against 3/15 for termination for convenience).

No existing definition or published value changed — the older numbers are re-derivable from the
same file — and both are now recorded per run (`identified@k`,
`clause_recall_given_contract@k` in `services/eval/metrics.py`, printed by
`services/eval/report.py`). Keeping them separate matters for the roadmap: contract
identification is fixed by putting a document in the query or by lexical/hybrid ranking, while
page accuracy is fixed by D7's derivation and by reranking. Reported as one number they would
have pointed at the wrong one.

**Suspicion, checked 2026-11-28 — rejected.** Both page misses (`g012` expected p24, returned
p25; `g026` expected p31, returned p32) landed on the page after the expected one, which looked
like D7's derived page being off by one. It is not: the gold span sits on the expected page in
both the extracted PDF and the stored chunks (only that page contains it; the DB and PDF page
numbering agree), so the derivation stands and no D7 change is needed. The two misses are
different failures — `g026` is the *continuation page of the same clause* (`§11.2` splits across
the p31→p32 break and the retriever took the half with the sub-items), while `g012` is a
*different termination article* (`§18` on p25 rather than the annotated `§17.2` on p24).
Consequence: page-exact `page_rank` scores a clause split by a page break the same as a wrong
clause. Deciding whether an adjacent/continuation page should count as a hit is an open metric
question, not something to change silently — the published `recall@8 = 0.0667` is scored under
the definition in force.

---

## D18 — A clause's continuation page does not count as a page hit
**2026-11-28.** Decision after auditing the two page misses (`services/eval/audit_pages.py`,
offline, no quota). The question was whether `page_rank` should credit a hit on the page next to
the annotated one, since a clause can run over a page break.

What the audit found: `g026` is a genuine continuation (page 31 ends mid-`§11.2(a)`, page 32 opens
at sub-item `b`), while `g012` is a *different* termination article (`§18`) on the page after the
annotated `§17.2`. Both were adjacent, so adjacency alone cannot separate them.

Measured, all from the committed run (definitions in `docs/results.md`):

| definition | value |
|---|---|
| exact page, `recall@8` (unchanged headline) | 0.0667 (2/30) |
| `page_or_adjacent@8` (mechanical ceiling) | 0.1333 (4/30) |
| continuation-aware (audited: 2 exact + `g026`) | 0.1000 (3/30) |

Reasons for keeping `page_rank` exact: adjacency credits the wrong clause (`g012`); a
continuation-aware rule needs page text at scoring time and a layout heuristic whose only
validation is 2 items; and the exact number is the one a reader can re-derive without trusting a
classifier. Both alternatives are published instead, so the cost of exactness is visible rather
than argued.

**Unverified / open:** the continuation classifier (footer + shared header stripped, then "does
the page open a numbered section or resume mid-clause?") is a heuristic. It must be validated on
a larger audited sample before continuation-aware scoring could ever become a headline number.

---

## D19 — Adopt hybrid (dense + Postgres full-text) as the default retriever
**2026-11-29.** Decision after measuring a lexical signal alongside the dense retriever against
the committed run (`--no-generate`, no quota). The binding ceiling is contract identification
(D17): governing-law clauses are near-identical across 50 agreements, and dense cosine barely
separates them. Postgres full-text (`to_tsvector('english', text)` / `plainto_tsquery`, GIN
index) adds a cheap, local, dependency-free signal, fused with dense by reciprocal rank fusion
(RRF, k=60, 50 candidates per signal).

Measured, all from committed runs (docs/results.md, "Hybrid retrieval" section):

| k | dense contract hit | dense clause page | hybrid contract hit | hybrid clause page |
|---|---|---|---|---|
| 1 | 0/30 | 0/30 | 2/30 | 1/30 |
| 3 | 3/30 | 2/30 | 3/30 | 1/30 |
| 8 | 4/30 | 2/30 | 8/30 | 6/30 |

Adopted as default (`retrieve()` and `run_eval --retriever` now default to `hybrid`): the product
operates at k=8, where hybrid strictly dominates dense on contract identification (4 → 8),
clause-page recall (2 → 6), MRR (0.0222 → 0.0656) and the conditional rate (0.5 → 0.75). k=1
also improves on both metrics.

**The cost, stated not blurred:** clause-page recall at k=3 *drops* from 2/30 to 1/30 and the
conditional rate from 0.6667 to 0.3333, even though contract hit@3 is unchanged (3/30). The
fusion reorders within a contract at small k. This is one item on n=30 (3.3 points) and does not
affect the default operating point, but it is recorded rather than hidden, and it is the reason
the fusion's within-contract ranking is a candidate for a future reranker rather than a finished
answer.

Dense is retained as an ablation (`--retriever dense`, `retrieve(..., retriever="dense")`) and the
Week-1 dense run stays the comparison baseline, so the gain is always re-derivable. Lexical alone
(6/30 contract, 4/30 page at k=8) already beats dense, and fusion beats either signal alone at k=8.

**Unverified:** fusion weights are untuned (RRF k=60 default, equal weighting); the k=3 page dip
may be reducible by tuning or by a reranker, but that is unmeasured. n=30 means every number above
is a direction, not a precise level.

## Open questions to resolve before they bite

1. **Free-tier rate limits** (D1) — read the pricing page, record observed limits in the cost log.
2. ~~**Recall@8 definition**~~ — **resolved 2026-11-28 in D14** (exact match on the derived
   `expected_page`, with `doc_recall` reported alongside), copied verbatim into
   `docs/results.md`.
3. ~~**Answer correctness**~~ — **implemented and first measured 2026-11-28 in D15**: containment
   and cited-page accuracy, both labelled weak, with a partial (12/30) run in `docs/results.md`
   because the free tier caps generate requests at 20/day.
3b. ~~**Page derivation (D7)**~~ — **resolved 2026-11-28**: the span is on the derived page for
   both suspects; the misses are a clause continuing onto the next page (`g026`) and a different
   termination article (`g012`). Whether a continuation page counts as a hit was decided in
   **D18**: it does not, but the adjacency ceiling and the audited continuation-aware figure are
   both published.
4. **Cost log** — token counts are recorded per item in every run file (42,288 in / 1,803 out for
   the 2026-11-28 answer run). Currency cost is $0.00 on the free tier; a paid-tier run would
   need its price per token recorded here.
5. ~~**Chunk window vs. embedder limit**~~ — **resolved 2026-11-28 in D11**: re-chunked in
   tokens, `chunks_over_token_ceiling: 0`, so the published baseline retrieves over complete
   chunks.

---

## D20 — Page label rule for clauses and page breaks
**2026-11-29. Written before further runs; not to be changed after seeing results.**

`expected_page` for a gold item is the page on which the clause's annotated span **starts**
(D7): locate a normalised prefix of the CUAD answer span in our own pdfplumber page text and
record the page of its first occurrence. If the span is split across a page break, the page
label is the page of the **first character of the span**, not the page where the majority of
the text sits and not the page where the clause ends.

Consequences, fixed by this rule:
- A clause that begins on page p and continues onto p+1 is labelled p. The continuation page
  p+1 is **not** a page hit (D18); `page_rank` requires the exact starting page.
- `page_or_adjacent@k` and the audited continuation-aware figure remain published alongside
  the exact number, so the cost of the rule stays visible.
- `page_chunks` (oracle mode) hands the model every chunk on the single labelled page only;
  it does not concatenate the continuation page. Generation on a split clause is therefore
  measured on the starting page's text, and any answer gap on split clauses is attributed to
  retrieval/chunking, not to oracle generation.
- Chunking never crosses a page boundary (D9), so a chunk's `page` is always the page its
  text starts on; no chunk is ever labelled with a page it only partially occupies.

This rule is applied uniformly to new gold items, to re-derived pages, and to any future
clause type. It may only be revised by a new decision entry that records the old and new
numbers side by side.

---

## D21 — Contract-identification stage: built and measured, **not adopted as default**
**2026-11-29.** The binding ceiling is contract identification (D17): with 50 agreements and
generic gold questions, an item must pick the right contract before its page can be in the top k.

**What was built.** `identify_contracts()` in `packages/core/retrieve.py` ranks *contracts* with
two document-level signals fused by the same RRF (k=60) as chunk retrieval: the mean cosine of
each contract's best 5 chunks (`db.document_dense_scores`) and `ts_rank` over the whole document
text (`db.document_lexical_scores`, length-normalised). `retrieve(..., candidate_docs=N)` then
runs chunk retrieval only inside the top N contracts (`doc_id = ANY(%s)`, bound as one array).
`run_eval --candidate-docs N` records `candidate_docs`, a per-item `stage1_rank`, and the metric
`stage1_doc_recall` — the stage-one ceiling on every chunk-level number in the run.

**Measured** (30 gold items, hybrid, `--no-generate`, no quota; runs under `docs/runs/`):

| configuration | stage-one contract recall | contract hit@k | clause page@k | MRR@k |
|---|---|---|---|---|
| unscoped, k=8 | n/a | 8/30 | 6/30 | 0.0656 |
| two-stage, N=20, k=8 | **16/30 (0.5333)** | 9/30 | **6/30** | 0.0473 |
| unscoped, k=20 | n/a | 13/30 | 8/30 | 0.0717 |
| two-stage, N=20, k=20 | 16/30 (0.5333) | 12/30 | **6/30** | 0.0473 |

Paired tests (`services/eval/compare_runs.py`): at k=8 clause page 6/30 vs 6/30, McNemar
b=1 c=1 p=0.4795; at k=20 8/30 vs 6/30, b=3 c=1 p=0.6171. **No lift, in either direction of
significance.**

**Plumbing check.** `--candidate-docs 50` (all contracts retained) reproduces the unscoped run
exactly — recall@8 0.2000, doc_recall@8 0.2667, MRR 0.0656, `stage1_doc_recall` 1.0 — so the
filter is faithful and the comparison is fair, not an artefact of the SQL change.

**Why identification improved but page recall did not.** Stage one really does identify contracts
better than a top-8 chunk list (0.5333 against 0.2667): it aggregates ~5 chunks plus the whole
document's text, which is far steadier than one chunk's score. But page recall@k asks a different
question — whether *one specific chunk* outranks every chunk from every other candidate. Filtering
the pool to 20 contracts does not give each contract a share of the k slots; the list still fills
with whichever chunks score highest, several from the same contract. Eight citation slots can
address at most eight contracts, so identification above ~8/30 cannot show up in page recall@8 at
all. At k=20 the filter removes chunks that were genuinely competing for slots and the page rate
falls from 8/30 to 6/30 (direction, p=0.6171).

**Decision.** Not adopted as the default path: it does not improve the product number and it costs
an extra round trip. It stays available as an explicit configuration (`--candidate-docs`,
`retrieve(..., candidate_docs=...)`) because it is the measured way to ask "was the contract
found?" separately from "was its page found?", and `stage1_doc_recall` is now recorded for any run
that uses it.

**Next step if this is pursued** is *per-contract drill-down at a stated slot budget* (return c
chunks from each of the N candidates and score recall against the total budget N×c), not a larger
hard filter. That is a different metric and must be defined before it is measured.

**Unverified / tuning caveat.** `N=20`, `DOC_CHUNKS=5` and `RRF_K=60` were chosen from an
exploratory sweep over this same gold set, so any small difference here is optimistic. Only two
candidate counts are recorded in run files (`N=20` measured, `N=50` as the plumbing check); the
wider exploratory sweep was never written to a run file and is **not** published as a result.
The document-level lexical score
materialises `to_tsvector` over the whole document per query, which is fine at 50 contracts and
would need a stored document vector at corpus scale.

---

## D22 — Graded answer metric replaces verbatim containment as the headline
**2026-11-29.** `answer_containment` required the normalised CUAD span verbatim inside the answer.
A correct paraphrase therefore scored 0, and the 2026-11-28 answer run published 0/12 with the
caveat that this was "a floor, not a grade" — a number that cannot distinguish "wrong" from
"worded differently".

**What replaces it.** `answer_span_f1` — ROUGE-L F1 over normalised tokens (longest common
subsequence), 0..1, which is a strict generalisation of the old check: verbatim containment scores
1.0, a paraphrase keeping the operative wording scores high, no shared wording scores ~0.
`answer_span_hit` is the binary at `GRADED_HIT_THRESHOLD = 0.5`, fixed before measuring. Both are
reported over **all** items (a missing answer is a miss) and over **answered** items, with
`answer_coverage` beside them, exactly as before (D15). The strict metric is kept as
`answer_containment` for continuity with earlier runs and is labelled legacy.

**Measured by re-grading the committed answer run** (`services/eval/regrade_answers.py`, which
reads stored answers and the frozen gold — no model call, no quota): over its 12 answered items,
mean `answer_span_f1` = **0.1834**, `answer_span_hit@0.5` = **0/12**, legacy containment =
**0/12**. So the graded metric recovers partial signal the binary threw away, without inventing a
single hit: those 12 answers were generated from mostly wrong contracts, and none of them
paraphrases the gold span closely enough to clear 0.5.

**Definitional check** (not a result): an answer equal to the gold span scores 1.0; an unrelated
sentence scores 0.08; a correct span padded with unrelated sentences drops to 0.72 because
precision is measured against the whole answer.

**Limitation, stated up front.** It is lexical. It cannot tell "governed by Delaware law" from
"not governed by Delaware law", and it cannot recognise a correct paraphrase that shares no
wording. It is published beside citation accuracy, never as legal correctness.

---

## D23 — Per-contract drill-down metric: recall at a stated slot budget (N × c)
**2026-11-29, defined before measuring.** D21 showed that filtering chunks to the top 20 contracts
does not lift page recall, because a hard filter still spends the k citation slots however the
scores fall — several slots on one contract, none on another. The honest way to test whether stage
one's identification advantage is *usable* is to give every identified contract its own share of
the budget and count the slots it costs.

**The metric.** For a gold item, stage one returns `N` candidate contracts in rank order
(`identify_contracts`, D21). Drill `c` chunks from each candidate with ordinary chunk retrieval
restricted to that contract (`retrieve(..., doc_id=<contract>)`), and lay them out **round-robin in
stage-one order**: slot (r, i) is the r-th best chunk of the i-th candidate, with r = 1..c in the
outer loop. The **slot budget** is `B = N × c`, the number of passages a model would be shown.

- `drill_page_rank@Nxc` — 1-based index in that round-robin order of the first slot whose
  `(doc_id, page)` equals the gold page; `None` if the page is not in the pool.
- `drill_page_recall@Nxc` — share of gold items with `drill_page_rank@Nxc <= N × c`. Because the
  pool holds exactly `N × c` slots (fewer only when a contract has fewer than `c` chunks), this is
  the **order-free pool recall**: "after giving each of the N candidates c passages, is the gold
  page in the pool?" The round-robin order matters only for cut points below `N × c`, and it makes
  the curve prefix-consistent: the `c=1` pool is a prefix of the `c=2` pool, which is a prefix of
  `c=3`.
- `drill_contract_recall@N` — share of items whose gold contract is among the N candidates. The
  ceiling: page recall cannot exceed it. `drill_page_recall@Nxc = drill_contract_recall@N ×
  drill_clause_recall_given_contract@Nxc`, and that identity is asserted in the run.
- `unscoped_page_recall@B` — the **equal-budget baseline**: the same items and the same question,
  one unscoped hybrid query truncated to `B` hits, i.e. `recall@B` from the existing metric
  family. Without it a larger budget would look like an improvement, which is exactly the error
  D21 avoided.

**Accounting.** Slots, not items: `B` is what the model reads, so a duplicate page inside the pool
consumes two slots and is not deduplicated. `drill_slots_used@Nxc` records the slots actually
returned (a contract with fewer than `c` chunks yields fewer) and `drill_distinct_pages@Nxc` the
distinct pages in the pool, so slot efficiency is visible. Every rate gets a Wilson 95% interval.

**Pre-registered configuration:** `N = 20` (the D21 default — 40% of the 50-contract corpus),
`c ∈ {1, 2, 3}` so the budgets are `B ∈ {20, 40, 60}`. Nothing is tuned after seeing the numbers;
any other `N` or `c` is reported as exploratory, not as the headline.

**Pre-registered comparison:** paired by item against the equal-budget unscoped baseline, McNemar
on the binary page hit plus a paired bootstrap 95% CI for the difference.

**Pre-registered adoption rule.** The drill-down becomes the product path only if all three hold at
some `c`: (a) McNemar `p < 0.05`; (b) the bootstrap 95% CI of the difference excludes 0; and
(c) the gain is at least **+3/30 items (10 percentage points)** at `c = 1` or `c = 2`. The third
condition is not statistical, it is a cost condition: drill-down costs `N + 1` retrieval queries
per question instead of 1, so a one-item win cannot justify a 21× query increase. If the rule is
not met, the run is published as a measurement of the identification–page gap (how much budget
converts identification into a page hit) and single-query retrieval stays the product path.

**Pre-registered expectation, recorded so a surprise is visible:** identification is 16/30 and
scoped retrieval finds the page for most identified contracts, so the drill pool should land near
13–15/30 at 60 slots; the unscoped baseline at the same budget is unmeasured, so the comparison —
not the raw drill number — is the result. **A drill number is not a result on its own**: 14/30 at
60 slots is worse than 6/30 at 8 slots if the 60 slots cost 7× the context and 21× the queries.

**Measured result (run `docs/runs/20261129T123434Z-drill20x3.json`, 30 gold items, hybrid, no
generation, no quota; Wilson 95% intervals; equivalence check 40/40 contracts, 0 mismatches).**

| budget | drill (N=20) | equal-budget unscoped | diff | bootstrap 95% | McNemar |
|---|---|---|---|---|---|
| 20 slots (c=1) | 7/30 (0.2333) [0.118, 0.409] | 10/30 (0.3333) [0.192, 0.512] | −0.1000 | [−0.2667, +0.0667] | b=2 c=5, p=0.4497 |
| 40 slots (c=2) | 10/30 (0.3333) [0.192, 0.512] | 11/30 (0.3667) [0.219, 0.545] | −0.0333 | [−0.2000, +0.1333] | b=3 c=4, p=1.0000 |
| 60 slots (c=3) | 15/30 (0.5000) [0.332, 0.668] | 16/30 (0.5333) [0.361, 0.698] | −0.0333 | [−0.2667, +0.1667] | b=5 c=6, p=1.0000 |

**The pre-registered adoption rule is not met at any `c`** — there is no gain to test, let alone a
+3/30 gain. Drill-down is **not** adopted; single-query retrieval stays the product path.

**What the numbers mean.** Stage one identifies 16/30 contracts (ceiling, CI [0.361, 0.698]), and
the drill turns that into 15/30 pages: `drill_clause_recall_given_contract` is 0.4375 / 0.625 /
**0.9375** at c = 1 / 2 / 3, so once the contract is right, three passages are enough for 15 of 16.
But a single unscoped query allowed the same 60 slots already finds **16/30** pages — without
identifying anything — and the two strategies are not nested: unscoped@60 found the page on 6 items
where drill did not, drill found it on 5 where unscoped did not (net −1). **The identification
ceiling, not slot allocation, is the bottleneck**, and at 60 slots unscoped retrieval is not
constrained by it. The drill pool's page recall is capped at stage one's 16/30 by construction, so
this route cannot exceed unscoped in the large-budget regime.

**Implementation note (recorded, rule unchanged).** The metric is defined on
`retrieve(doc_id=<contract>)` per candidate, which is `N + 3` queries per item. The run implements
the identical row set with two window queries (`db.candidate_dense_ranked` /
`db.candidate_lexical_ranked`, RRF-fused per contract), i.e. **5 queries**, and proves the rows match
chunk-for-chunk on 40/40 contracts (the 20 candidates of the first 2 gold items). The pre-registered cost condition was written
against the naive `N + 1` cost, so it is conservative here; the rule is nonetheless applied exactly
as written. Relaxing it would be a new decision, taken before a new measurement, not a retroactive
edit to this one.

**Caveat on the baseline arm.** `unscoped_page_recall@20` here is 10/30, while the standalone k=20
run recorded 8/30. Both are real: the baseline arm is the top-B prefix of a `B_max = 60` RRF
fusion, and RRF over a deeper pool ranks differently from RRF over a 20-deep request
(`max(k, POOL)`). The drill comparison uses the same-fusion prefix, so it is internally consistent,
but the two `@20` numbers must not be quoted interchangeably.

---

## D24 — Oracle generation measured: the answer step is not the bottleneck
**2026-11-29.** D15 and D22 left answer quality unresolved because retrieval caps it: the
2026-11-28 answer run scored `0/12` on both correctness checks with only 2 of 30 gold pages in the
top 8, so the number could not tell a bad prompt from a bad retriever. `--mode oracle` (D16) hands
the model every chunk on the gold page and asks the same question through the same prompt `v1`,
which separates the two.

**What was run.** `run_eval --mode oracle --limit 20 --tag oracle20` — the first 20 gold items,
`gemini-3.8-flash`, prompt `v1`, temperature 0, no retrieval, free tier (20 generate requests/day).
Run file `docs/runs/20261129T133715Z-oracle20.json`; `docs/runs/20261129T134037Z-oracle20.json` is
a cache replay that added the run-level token totals and reproduced all 13 answers in 14.9 s
without a provider call. **13 of 20 items answered**: 2 × `503 UNAVAILABLE`, then 5 × `429` daily
quota. The 7 failures are provider behaviour and stay inside the 20-item denominators.

| metric | all 20 items | answered (13) |
|---|---|---|
| answer_coverage | 0.6500 [0.4329, 0.8188] | — |
| answer_span_f1 (mean) | — | 0.7049 |
| answer_span_hit@0.5 | 0.5000 (10/20) [0.2993, 0.7007] | 0.7692 (10/13) [0.4974, 0.9182] |
| answer_containment (LEGACY) | 0.1000 (2/20) | 0.1538 (2/13) [0.0433, 0.4224] |
| answer_citation_correct | 0.6500 (13/20) | 1.0000 (13/13) |
| grounded | — | 1.0000 (13/13) |

**Paired against the same model under retrieved context.** `compare_answers` (new, below) pairs
the two answer runs on the 6 items both answered:

| | retrieved top-8 | gold page given | difference |
|---|---|---|---|
| mean answer_span_f1 | 0.1684 | 0.6789 | +0.5105, bootstrap 95 % [+0.3572, +0.6701] |
| answer_span_hit@0.5 | 0/6 | 4/6 | McNemar b=0 c=4, p=0.1336 |

**Decision.**

1. **No product change.** The generation path is not where the loss is: with the right page the
   same model answers in the clause's own wording and cites it every time. Future prompt work has
   to be justified by an oracle number, and the product number stays owned by `recall@k`.
2. **`answer_span_f1` remains the headline (D22), and this run is the evidence for it.** On the
   same 13 answers, verbatim containment credits 2 and the graded metric credits 10 — the strict
   check is ~5× too harsh on correct paraphrases. `answer_containment` stays published as LEGACY
   only.
3. **Oracle numbers are never merged with retrieval-mode numbers.** `mode` is in every run file;
   `answer_citation_correct` in oracle mode means "cited the page it was given", which is not a
   retrieval result and must not be quoted as one.
4. **Harness adopted (recorded, not silent):** `evaluate()` reconnects once on
   `psycopg.OperationalError` and records `db.reconnects` in the run file, after the live attempt
   died at item 9 on a dropped pooled connection and lost its run file; run-level `tokens` and
   `generation_ms_median` are now written (they were missing, so the cost log had to be re-derived
   by hand); `services/eval/compare_answers.py` (target `make compare-answers`) pairs two runs on
   answer outcomes, re-grading both from stored text against the frozen gold.

**Unverified.** The paired set is 6 items: the direction is unanimous on the discordant pairs and
the F1 interval excludes 0, but McNemar cannot reach significance at that n, so this is a
direction, not an effect size. Coverage is 13/20 and the item subset is the first 20 gold items,
not a random sample. No human or legal review; `answer_span_f1` rewards quoting the operative
wording, not being right in a legal sense. A 30-item oracle run needs billing or a second day.

**Where this leaves the project.** Both answer-side hypotheses are now measured and neither is the
lever: prompting is fine when the page is right (this entry), and identification-first retrieval
does not beat plain retrieval at equal budget (D23). The only measured lever left is retrieval
depth — 6/30 at k=8, 10/30 at 20, 16/30 at 60 slots in the D23 run — and a reranker inside the
retrieved pool, which is unmeasured and would need its own pre-registered comparison.

## D25 — Cross-encoder reranker over the hybrid pool: metric and comparison pre-registered
**2026-11-30, written before any reranker was run or downloaded.** D24 closed both answer-side
hypotheses and left exactly two measured levers: retrieval depth and "a reranker inside the
retrieved pool", the latter named but unmeasured. This entry fixes the metric, the comparison and
the adoption rule *before* the first reranker number exists, so the result cannot be a choice.

**What is reranked.** The default retriever's own candidate pool (D19): one unscoped hybrid query
returns `max(k, POOL) = 50` chunks, dense (bge cosine) and Postgres full-text fused by RRF with
`RRF_K = 60`. The pipeline is therefore `unscoped hybrid -> 50 candidates -> cross-encoder
reorder -> truncate to k`. Reranking **reorders, never filters or adds**: the pool is identical
before and after, so the ceiling on every reranked rate is the share of items whose gold page is
already in the 50-candidate pool, published as `pool_page_recall@50`. A reranker cannot create a
hit the pool does not contain, and this number makes that visible instead of implicit.

**Model.** `BAAI/bge-reranker-base`, run on CPU with `sentence-transformers` 6.3.0 /
torch 2.15.0, `max_length = 512`, batch size 16, temperature not applicable. Cross-encoder
(question, chunk) pairs, so unlike the bi-encoder it sees the question and passage together — the
signal the RRF fusion lacks, which is why D19 recorded the fusion's *within-contract* ordering as
the weak part. Chosen because it is the same family as the embedder, is a documented reranker (not
a generic similarity model), fits the 512-token chunk ceiling (D9/D11), and costs **no quota and
no new service**: local compute only, so there is no free-tier constraint of the kind that limited
D24. Default and cross-encoder scores are recorded per hit; the RRF score is kept, not overwritten.

**Metric (unchanged definitions, D14/D20).** `page_rank` remains the 1-based rank of the first
chunk whose `doc_id` **and** `page` equal the gold item's; `recall@k` its share with rank ≤ k,
`doc_recall@k` the contract-hit rate, `MRR@k` the mean reciprocal rank. No new page rule is
introduced and D18/D20 stand: a continuation page is not a hit.

**Why one run covers both k = 8 and k = 20.** Reranking the full 50-candidate pool is a *global
reordering*, and the un-reranked hybrid pool is the same 50 candidates at `k = 8` and at `k = 20`
because the internal pool is `max(k, 50)`. So truncating the reordered pool at 8 and at 20 is
exactly what `retrieve(k=8)` and `retrieve(k=20)` would return, and the ranks of the two cut points
are read from one ordering. The run records `page_rank`/`doc_rank` in the reordered order and
`baseline_page_rank`/`baseline_doc_rank` in the original RRF order for the **same** 50 candidates,
so the baseline arm is not a second retrieval that might differ — it is the same pool, unscored.
Metrics are reported at k ∈ {1, 3, 8, 20}; `k = 8` is the product operating point (D19), `k = 20`
is reported because D21/D23 showed the gap between them is where budget starts to matter.

**Comparison, pre-registered.** Paired by gold item, reranked arm vs the unscoped hybrid baseline
arm from the same run: McNemar on the binary page hit (`b` = rerank hit / baseline miss, `c` =
rerank miss / baseline hit) and a paired bootstrap 95% CI (2,000 resamples, seed 0,
`services/eval/compare_runs.py`) for the difference in `recall@k`. Every published rate carries a
Wilson 95% interval (`services/eval/metrics.py`).

**Adoption rule, pre-registered.** The reranker becomes the default retrieval path only if **all**
of these hold at the product operating point, k = 8:

1. McNemar `p < 0.05` on the discordant pairs;
2. the paired-bootstrap 95% CI of the difference in `recall@8` excludes 0;
3. the gain is at least **+2/30 items** (6.7 percentage points);
4. median `rerank_ms` per query is **≤ 1,500 ms** on this CPU.

Conditions 1–3 are the statistical bar for a 30-item set, where +1 item is noise. Condition 4 is a
cost condition and it is deliberately looser than D23's: reranking adds local compute to a query
that already exists (no extra database round trips, no extra model calls, no quota), so the bar is
"the citation step does not become the slow part", not a query-count multiple. If the rule is not
met, the reranker is published as a measured non-result and hybrid stays the default; it would then
be available only as an explicit flag, like `--candidate-docs`.

**Pre-registered expectation, recorded so a surprise is visible.** The pool ceiling should land
near the D23 unscoped budget numbers, ~14–15/30 at 50 slots, against a baseline of 6/30 at k=8 and
8/30 at k=20. Because D19's within-contract ordering is the known weakness (the k=3 page dip), the
prediction is that reranking gains more at small k than at k=20: roughly 8–10/30 at k=8. A result
at or below the baseline would say the cross-encoder does not separate near-identical legal
boilerplate better than RRF does, which is itself a useful measured answer, not a failure of the
harness. **A pool ceiling near the baseline makes the comparison uninformative rather than
negative**, and that will be stated if it happens.

**Not measured by this entry:** reranking inside a two-stage candidate set (D21), per-contract
drill-down pools (D23), any reranker other than the pre-registered one, and answer quality given a
reranked context (that needs generation quota and is a separate pre-registration).

**Measured result (run `docs/runs/20261130T080622Z-rerank20.json`, 30 gold items, unscoped hybrid,
50-candidate pool, `BAAI/bge-reranker-base` on CPU, no generation, no quota; Wilson 95% intervals;
wall 710.0 s).** Both arms come from the same retrieval: `page_rank` is the rank in the reordered
pool, `baseline_page_rank` the rank of the identical rows in their original RRF order.

| k | rerank clause page | baseline clause page | diff | bootstrap 95% | McNemar |
|---|---|---|---|---|---|
| 1 | 1/30 (0.0333) [0.006, 0.167] | 1/30 (0.0333) [0.006, 0.167] | 0.0000 | — | — |
| 3 | 1/30 (0.0333) [0.006, 0.167] | 1/30 (0.0333) [0.006, 0.167] | 0.0000 | — | — |
| 8 | **3/30 (0.1000)** [0.035, 0.256] | **6/30 (0.2000)** [0.095, 0.373] | −0.1000 | [−0.2667, +0.0667] | b=2 c=5, p=0.4497 |
| 20 | **8/30 (0.2667)** [0.142, 0.445] | **8/30 (0.2667)** [0.142, 0.445] | 0.0000 | [−0.1333, +0.1667] | b=3 c=3, p=0.6831 |

Contract hit and MRR move the same way or worse: 4/30 vs 8/30 at k=8 (McNemar b=3 c=7,
p=0.3428), 11/30 vs 13/30 at k=20 (b=3 c=5, p=0.7237), MRR@20 0.0572 vs 0.0717.
`pool_page_recall@50` = **8/30 (0.2667)** [0.142, 0.445].

**The pre-registered adoption rule is not met, on any of its four conditions.** There is no gain at
k=8 to test (conditions 1–3), and the measured cost fails condition 4 by an order of magnitude:
median `rerank_ms` = **18,546.8 ms per query** (50 passages × up to 512 tokens, CPU), against the
pre-registered ≤ 1,500 ms. The reranker is **not adopted**; hybrid stays the default and the
cross-encoder is reachable only through `--rerank` / `retrieve_reranked()`.

**What the numbers say, beyond "no".**

1. **At k=20 the reranker exactly reaches the pool ceiling.** All 8 pages present in the 50
   candidates are in the top 20 after reordering, and the 22 pages that are not in the pool cannot
   be found by any reordering. So at this depth reordering has nowhere left to add: what binds is
   *pool membership*, not order. That is the same 8/30 D23 measured for unscoped retrieval at 20
   slots, from a different pipeline.
2. **At k=8 it is a wash with a negative direction, and the mechanism is contract choice.** RRF
   already had 6 of the 8 reachable pages in the top 8; the cross-encoder keeps 3 (2 gained, 5
   lost). The losses are diagnostic: four of the five are governing law — `g005` 1 → none, `g027`
   4 → none, `g015` 5 → none, `g025` 8 → 14 (`g024` is the fifth, 7 → 9) — while the gains are
   `g007` (9 → 6) and `g029` (43 → 7). Contract hits fall 8/30 → 4/30, including `g003`, whose gold
   contract RRF had ranked 1st. A cross-encoder asked "what law governs this agreement?" against
   fifty near-identical governing-law clauses does not prefer the right contract more reliably
   than the fusion does; it prefers different contracts.
3. **The cost is not a tuning detail.** 18.5 s per query on this CPU is ~12× the pre-registered
   ceiling and roughly 60× the hybrid retrieval latency (~300 ms). A GPU, a smaller cross-encoder
   or a shallower rerank pool would all be a *new* pre-registration, not a correction of this one.

**What the pool ceiling leaves as the next lever.** `pool_page_recall@50` = 8/30 reproduces the
published k=20 result and is well below D23's 16/30 at 60 slots. Since reordering cannot add
members, the unmeasured question is the one D23 already pointed at: *what does pool depth cost and
buy between 20 and 60 candidates, with no reranker at all*. That is a dose-response measurement of
`k`, not a new model.

**Implementation note (recorded, rule unchanged).** The reranker is loaded once per process; the
first attempt at this run was discarded because `_reranker()` was missing its `@lru_cache`, so the
~1 GB model reloaded per item and the command hit a 295 s wall without producing a run file. It was
fixed before the recorded run (the log shows two weight loads total, not one per item), and no
number from the discarded attempt is published. `services/eval/compare_runs.py --arm-baseline`
does the paired test from the single run file, so the two arms cannot drift.

**Unverified.** One reranker, one configuration, one CPU; `max_length`, batch size, pool depth and
any score normalisation are untuned and unexamined. Page-level only: a page in the top k can still
produce a wrong answer. n=30, so a 3-item difference is ~10 points and both arms' intervals overlap
heavily; the honest reading is "no measured improvement", not "proven harm".

## D26 — Retrieval-depth dose-response between 20 and 60 slots: metric, comparison and decision rule pre-registered
**2026-11-30, written before the run.** D25 showed the cross-encoder could not add anything because
only 8 of 30 gold pages were in the 50-candidate pool: at k=20 it reached the ceiling exactly, so
ordering was not the constraint — membership was. That leaves depth as the one measured lever still
unexplored, and it has been measured only in fragments: 6/30 at k=8 (D19), 8/30 for a standalone
k=20 request (D21), 10/30 at 20 slots and 16/30 at 60 slots inside the D23 drill run. Those numbers
do not line up because each came from a different fusion depth (D23's own caveat).

**What is measured.** One unscoped hybrid query per gold item with the per-signal candidate pool
**fixed at 60** for every cut point, fused by the same RRF (k=60) as the default retriever, then
truncated at K ∈ {20, 30, 40, 50, 60}. Because the pool is fixed, the five cuts are prefixes of one
ordering: the K=30 set contains the K=20 set. This is a dose-response in **citation slots**, which is
what the model actually reads, and it removes the D23 inconsistency by construction — every point
on the curve comes from identical retrieval.

The per-signal pool is deliberately not varied here. At K=20 a 20-deep per-signal fusion is a
different ranking, not a prefix of the 60-deep one; that comparison is the D23 caveat, not this
question, and mixing the two would confound "more slots" with "a different fusion".

**Metrics.** Unchanged definitions (D14/D20): `page_rank` = rank of the first chunk whose `doc_id`
**and** `page` equal the gold item's; `recall@K` its share with rank ≤ K; `doc_recall@K` the
contract-hit rate; `MRR@60` the mean reciprocal rank. Two additions, both defined here before use:

- `pool_page_recall@60` — share of items whose gold page is anywhere in the 60-deep fused ordering.
  It is the ceiling of the curve and equals `recall@60`.
- `context_tokens@K` — median over items of the summed `token_count` of the first K retrieved chunks,
  i.e. the passage-token context a model would read at that depth. This is the **price** side of the
  curve; it is reported at every K, not only the chosen one.

Every rate carries a Wilson 95% interval. Marginal yield per 10-slot band (`K−10 → K`) is reported as
a count of newly-found items, derived from the per-item ranks in the run file.

**Pre-registered expectations, recorded so a surprise is visible.** The D23 run's 60-deep fusion gave
10/30 at 20 slots and 16/30 at 60, so the curve should land near 10/30 at K=20, ~12–13 at 30, ~14 at
40, ~15 at 50 and 15–16 at 60: roughly **1.5–2 items per extra 10 slots**, with diminishing returns
after 40. If the K=20 point reproduces **10/30** rather than the standalone run's 8/30, that confirms
D23's caveat is about fusion depth and not an error. A curve that is flat between 20 and 60 would
contradict D23 and would need explaining before anything is adopted.

**Comparison, pre-registered.** Two inferential comparisons only, because the curve itself is nested
and therefore monotone by construction — a Wilcoxon/McNemar test between adjacent cuts would be
testing arithmetic:

1. **K=20 here vs the published standalone k=20 run** (`docs/runs/20261129T115722Z-unscoped-k20.json`,
   8/30): paired McNemar + 2,000-resample paired bootstrap. This isolates the fusion-depth effect at
   identical citation depth and is the test of D23's caveat.
2. **K=60 here vs the published k=20 run**: paired McNemar + bootstrap on the 40 extra slots. This is
   the "is more context worth it" test, and it is the only one that could justify a deeper default.

Both use `services/eval/compare_runs.py`, which reads run files only.

**Adoption rule, pre-registered.** The product default stays **k=8** unless some K satisfies all of:

1. `recall@K` beats the published k=8 baseline (6/30) by **at least +6/30** (20 percentage points);
2. paired against that baseline, McNemar `p < 0.05` and the bootstrap 95% CI of the difference
   excludes 0;
3. median `context_tokens@K` ≤ **10,000**, i.e. about 3× the current k=8 context.

Among the K that pass, the adopted depth is the **smallest** passing K, not the largest: extra slots
beyond the first passing point buy fewer items per token and every slot is paid for on every query.
Condition 3 is a product budget, not a statistical one, and it is set before the numbers are seen —
if the curve turns out to be affordable only at 20–30 slots, that is the answer, and if no K passes,
k=8 stays and the curve is published as the measured price of context.

**What this does not measure:** per-signal fusion depth (the D23 caveat), lexical-only or dense-only
depth curves, two-stage or drill pools, reranking (D25), any answer-quality effect of a longer
context (that needs generation quota and its own pre-registration), and latency under concurrency.

**Measured result (run `docs/runs/20261130T081536Z-depth60.json`, 30 gold items, unscoped hybrid,
per-signal pool fixed at 60, cut points 8/20/30/40/50/60, no generation, no quota; Wilson 95%
intervals; wall 87.0 s).** Every point is a prefix of one fused ordering.

| K | clause page | Wilson 95% | contract hit | median context tokens |
|---|---|---|---|---|
| 8 | **5/30 (0.1667)** | [0.073, 0.336] | 7/30 (0.2333) | 3,657 |
| 20 | **10/30 (0.3333)** | [0.192, 0.512] | 16/30 (0.5333) | 8,852 |
| 30 | **10/30 (0.3333)** | [0.192, 0.512] | 16/30 (0.5333) | 13,084 |
| 40 | **11/30 (0.3667)** | [0.219, 0.545] | 17/30 (0.5667) | 17,153 |
| 50 | **13/30 (0.4333)** | [0.274, 0.608] | 19/30 (0.6333) | 21,239 |
| 60 | **16/30 (0.5333)** | [0.361, 0.698] | 22/30 (0.7333) | 25,572 |

`pool_page_recall@60` = **16/30 (0.5333)** [0.361, 0.698] — the curve ends exactly at its ceiling,
and reproduces D23's 16/30 at 60 slots from an independent run. MRR@60 0.0762. Cost is ~426 passage
tokens per slot; 60 slots is **6.99×** the k=8 context.

Marginal yield by band: 8→20 **+5**, 20→30 **0**, 30→40 **+1**, 40→50 **+2**, 50→60 **+3**.

**Paired against the published k=8 baseline (6/30), same items:**

| K | recall | diff | bootstrap 95% | McNemar |
|---|---|---|---|---|
| 20 | 10/30 | +0.1333 | [+0.0333, +0.2667] | b=4 c=0, p=0.1336 |
| 30 | 10/30 | +0.1333 | [+0.0333, +0.2667] | b=4 c=0, p=0.1336 |
| 40 | 11/30 | +0.1667 | [+0.0333, +0.3333] | b=5 c=0, p=0.0736 |
| 50 | 13/30 | +0.2333 | [+0.1000, +0.4000] | b=7 c=0, p=0.0233 |
| 60 | 16/30 | +0.3333 | [+0.1667, +0.5000] | b=10 c=0, p=0.0044 |

And the two pre-registered fusion/depth comparisons: **K=20 here vs the published standalone k=20
run** is 10/30 vs 8/30, McNemar b=2 c=0, p=0.4795, CI [+0.0000, +0.1667] — the D23 caveat confirmed
in direction (a 60-deep fusion finds two more pages at the same 20 slots) but not significantly, on
30 items. **K=60 vs the published k=20** is 16/30 vs 8/30, b=8 c=0, p=0.0133, CI [+0.1333, +0.4333].
At the small end, this run's own k=8 point is 5/30 against the published 6/30 (b=0 c=1, p=1.0): a
60-deep fusion is one item *worse* at k=8, so fusion depth is not free at small k either.

**The pre-registered decision rule fails for every K, and the way it fails is the finding.**

| K | (1) ≥ +6/30 over k=8 | (2) p<0.05 and CI excludes 0 | (3) ≤ 10,000 tokens | passes |
|---|---|---|---|---|
| 20 | +4 ✗ | p=0.1336 ✗ | 8,852 ✓ | no |
| 30 | +4 ✗ | p=0.1336 ✗ | 13,084 ✗ | no |
| 40 | +5 ✗ | p=0.0736 ✗ | 17,153 ✗ | no |
| 50 | +7 ✓ | p=0.0233 ✓ | 21,239 ✗ | no |
| 60 | +10 ✓ | p=0.0044 ✓ | 25,572 ✗ | no |

**k=8 stays the default.** The depths that beat the current product by a statistically significant
margin (50 and 60) each need 2.1–2.6× the pre-registered context budget, and the only depths inside
the budget (8–20 slots) buy +4/30 with p=0.13. On this evidence more context does work; it is simply
priced above what the product can spend per query. That is the measured answer, not a failed run.

**What the curve's shape says, and what it does not.** The plateau at 20→30 is not a property of
"30 slots" in general: in this ordering the 16 reachable gold pages sit at ranks
**[1, 4, 5, 6, 8, 9, 10, 12, 13, 20]** and then **[38, 43, 48, 54, 57, 58]** — nothing between 21 and
37 — so the band 20→30 can only contain zero items here. The pre-registered expectation of a smooth
1.5–2 items per band was wrong in the middle of the curve and right at its ends; one 30-item ordering
cannot tell "depth has a threshold near slot 38" from "these 30 questions happen to cluster". The
per-clause split is consistent with D19/D25 though: governing law gains most of the deep items
(4 → 8 → 8 → 9 → 10 → 12 at 8/20/30/40/50/60) against termination's 1 → 2 → 2 → 2 → 3 → 4, i.e. the
extra slots buy *contract identification* on near-identical clauses, not within-contract precision.

**Not adopted, and not because depth failed.** Depth is the first lever measured here that moves the
product number with a significant result (16/30 at 60 slots, p=0.0044). What blocks it is the token
budget set before the run. Revisiting that budget — or measuring whether a shorter, clause-level chunk
gets the same page for half the tokens — is a new pre-registration, not an edit to this rule.

**Unverified.** One corpus, one fusion (RRF k=60), one ordering per item; the fusion depth is fixed at
60 and its effect is only measured at k=8 (5 vs 6) and k=20 (10 vs 8). Page-level only: a page in the
top 60 can still yield a wrong answer, and no answer was generated. n=30, so a 3-item band is ~10
points. No latency-under-concurrency measurement; only wall clock (87.0 s for 30 items, 2.9 s/item).

## D27 — Clause-level chunks for a deeper context inside the same token budget: pre-registered
**2026-11-30, written before any clause-level chunk was built, embedded or run.** D26 measured the
depth curve and found the product's real constraint is price, not effect: 60 page-level slots find
16/30 gold pages (p=0.0044 against k=8) but read **25,572** median passage tokens, 2.6× the
pre-registered 10,000-token budget. 20 slots fit the budget (8,852 tokens) and find only 10/30.
The open question is whether the *same* pages can be reached at 50–60 slots for **about half** the
tokens, by retrieving smaller units.

**What is built.** A second, independent index: the same 50 PDFs, the same page-bounded windowing
code (D9) and the same `BAAI/bge-small-en-v1.5` embedder, but windows of **160 tokens with 40-token
overlap** instead of 510/50, written to `data/chunks/clause-chunks.jsonl` and loaded into a separate
table `chunks_clause` (created `LIKE chunks INCLUDING ALL`). Nothing is replaced: the page-chunk
`chunks` table, its HNSW/GIN indexes and every committed run stay exactly as they are, and the
clause index is reachable only through `--chunk-table chunks_clause` / `retrieve(table=...)`.

**Why 160 tokens is a fair test and not a tuned number.** At 160-token windows, 60 slots can hold at
most 60 × (160 + 2) ≈ 9,720 tokens by construction, i.e. under the budget whatever the composition.
The parameters are chosen before seeing any number: 160 is the largest round ceiling whose 60-slot
maximum stays under 10,000, and 40-token overlap keeps the shared fraction at 25% rather than the
~10% of the page windows, so a clause split across a boundary is still visible from one side. This
is a *window-size* change, not clause detection: no clause boundary is modelled, and the name
"clause-level" means the unit is a clause-sized passage, not that a parser found clauses.

**Unchanged about the corpus.** Same gold set (frozen, hash-checked), same page rule (D20: a chunk
never crosses a page boundary, so its `page` is exact), same page-level metric (D14): `page_rank` is
the rank of the first chunk whose `doc_id` **and** `page` equal the gold item's; `recall@K` its share
with rank ≤ K. Only the retrieval unit changes, so any difference is attributable to granularity.

**What is measured.** The D26 protocol on the clause index: one unscoped hybrid query per item with
the per-signal pool fixed at 60, cut at K ∈ {8, 20, 30, 40, 50, 60}, page recall + Wilson 95%
intervals, contract hit, MRR@60, and `context_tokens@K` at every cut. Cut points are prefixes of one
fused ordering, so the curve is internally consistent exactly as in D26.

**Pre-registered comparisons** (`services/eval/compare_runs.py`, paired by item, McNemar + 2,000-
resample bootstrap):

1. **clause@60 vs `20261130T081536Z-depth60.json` K=60** (16/30) — does granularity lose the deep
   pages?
2. **clause@60 vs the same run at K=20** (10/30, 8,852 tokens) — the equal-budget test: at roughly
   the same context, does clause-level retrieval find more pages?
3. **clause@8 vs the published page-chunk k=8** (`20261129T101248Z-unscoped-hybrid.json`, 6/30) —
   does granularity damage the current product operating point?

**Adoption rule, pre-registered.** Clause-level chunking is adopted as the retrieval corpus only if
**all** of:

1. **Price:** median `context_tokens@60` ≤ **10,000** *and* ≤ **50%** of the page-chunk 60-slot
   context (25,572 → ≤ 12,786).
2. **Parity at depth:** `recall@60` ≥ **15/30** (no more than one item below the page-chunk 16/30)
   and comparison 1 shows no significant loss (McNemar `p ≥ 0.05`).
3. **No regression at the default:** `recall@8` ≥ **5/30** (no more than one item below 6/30).

If all three hold, the corpus changes and the product default depth becomes the **smallest**
K ∈ {40, 50, 60} whose `recall@K` is within one item of `recall@60` and whose median context is
≤ 10,000 — i.e. the cheapest depth that gets the deep-context result. If any condition fails,
page-level chunks stay the corpus, k=8 stays the default, and the run is published as the measured
granularity trade-off.

**Pre-registered expectation, recorded so a surprise is visible.** Smaller units lose surrounding
context, which the dense and lexical signals both use: a 160-token window can be about governing law
without naming the contract, so I expect **contract identification to fall** (page-chunk 22/30 at 60
slots) and page recall with it, to roughly **12–15/30 at 60 slots**, while context drops to ~9,000
tokens. The plausible shape is therefore "cheaper but worse", in which case the rule fails and the
useful residue is the price/quality frontier point. A result *above* 15/30 would say the finer unit
finds pages the page chunks miss, which would contradict the usual "chunks need context" intuition
and should be checked for a chunking artefact (e.g. duplicate pages crowding the pool) before being
believed.

**Not measured:** clause boundaries as a parsing problem, other window sizes, any reranker on this
index (D25), embeddings other than bge-small, answer quality at the new context (needs quota), and
latency at corpus scale. One 30-item gold set, one corpus of 50 contracts.

**Correction, 2026-11-30 (found while measuring D27).** The protocol above says the per-signal
candidate pool was fixed at 60. It was not: pgvector's HNSW scan returns at most `hnsw.ef_search`
rows, which defaults to **40**, so `LIMIT 60` silently returned 40 dense candidates. The fused
ordering still held 60 slots (lexical supplied 60), so every published D26 number is a real
60-slot result — but it was 40 dense + 60 lexical, not 60 + 60. Re-running the identical protocol
with `hnsw.ef_search` raised (`db.ensure_ef_search`, run
`docs/runs/20261130T084526Z-depth60-fix.json`) reproduces **every D26 metric unchanged**: 5/10/10/
11/13/16 at k=8/20/30/40/50/60, MRR@60 0.0762, identical median context tokens. So no D26 number is
revised; only the description of the dense arm was wrong. The same cap affected the "50 candidates
per signal" wording in D25 — its fused pool was still 50 rows, so its ceiling argument stands — and
it is now fixed for all future runs.

**Measured result (corrected run `docs/runs/20261130T084706Z-clause60-fix.json`; 30 gold items,
unscoped hybrid, per-signal pool 60 with `hnsw.ef_search` fixed, cut points 8/20/30/40/50/60, no
generation, no quota; Wilson 95%; wall 92.0 s).** Corpus: 4,657 clause chunks over 1,024 of 1,025
pages (one 57-word redaction-only exhibit page falls below the 50-word-piece floor), median 160
tokens, 706,120 tokens total.

| K | clause page | Wilson 95% | contract hit | median context tokens |
|---|---|---|---|---|
| 8 | 6/30 (0.2000) | [0.095, 0.373] | 8/30 (0.2667) | 1,273 |
| 20 | 11/30 (0.3667) | [0.219, 0.545] | 15/30 (0.5000) | 3,133 |
| 30 | 13/30 (0.4333) | [0.274, 0.608] | 18/30 (0.6000) | 4,620 |
| 40 | **16/30 (0.5333)** | [0.361, 0.698] | 22/30 (0.7333) | 6,164 |
| 50 | 16/30 (0.5333) | [0.361, 0.698] | 23/30 (0.7667) | 7,684 |
| 60 | **17/30 (0.5667)** | [0.392, 0.726] | 24/30 (0.8000) | 9,169 |

`pool_page_recall@60` = 17/30 (0.5667), so the curve again ends at its own ceiling. MRR@60 0.1167
(page chunks: 0.0762).

**Pre-registered comparisons:**

| comparison | clause | page chunks | diff | bootstrap 95% | McNemar |
|---|---|---|---|---|---|
| clause@60 vs page@60 | 17/30 | 16/30 | +0.0333 | [−0.1333, +0.2000] | b=4 c=3, p=1.0000 |
| clause@60 vs page@20 (equal budget) | 11/30 | 10/30 | +0.0333 | [−0.1667, +0.2333] | b=5 c=4, p=1.0000 |
| clause@8 vs published page k=8 | 6/30 | 6/30 | 0.0000 | [−0.1667, +0.1667] | b=3 c=3, p=0.6831 |
| clause@40 vs page@20 (exploratory, equal budget) | 16/30 | 11/30 | +0.1667 | [+0.0000, +0.3333] | b=6 c=1, p=0.1306 |

Contract identification also rises at depth (24/30 vs 22/30, p=0.6831), against the pre-registered
expectation that smaller units would lose it.

**The pre-registered adoption rule passes on all three conditions.**

1. **Price:** median `context_tokens@60` = **9,169** ≤ 10,000 ✓ and **35.9%** of the page-chunk
   25,572 ✓ (the rule asked for ≤ 50%).
2. **Parity at depth:** 17/30 ≥ 15/30 ✓, and comparison 1 shows no significant loss (p=1.0000) ✓.
3. **No regression at the default:** `recall@8` = **6/30** ✓, identical to the published page-chunk
   k=8 at **1,273 tokens instead of 3,657**.

**Adopted.** The retrieval corpus is now the clause-level index (`chunks_clause`), and the product
default depth is **K = 40** — the pre-registered rule's choice: the smallest cut in {40, 50, 60}
within one item of the 60-slot result (16/30 vs 17/30) and inside the token budget, at **6,164**
median tokens. `DEFAULT_CHUNK_TABLE`/`DEFAULT_K` in `packages/core/retrieve.py` carry it; the API's
`MAX_K` rises to 60 so its own default validates; `run_eval --chunk-table chunks` keeps every
pre-D27 number reproducible on the page-window corpus. At K=40 the clause index finds 16/30 where
page chunks at the same *token* budget (K=20, 8,852 tokens) find 11/30 — the equal-budget figure the
project has been missing.

**Harness defect found and fixed during this measurement (recorded, not silently absorbed).** The
pre-fix clause run (`docs/runs/20261130T083506Z-clause60.json`) was measured when pgvector's
`hnsw.ef_search` cap of 40 silently truncated the dense arm: termination questions got a 44-slot
pool instead of 60, and that run credited **18/30** at K=60. With the cap raised every item gets 60
slots and the honest number is **17/30** — one item *lower*, because dense candidates at ranks
41–60 take RRF weight and reorder the fusion. Both run files are committed: the 18/30 is not a
result, it is the size of the defect on this metric. The identical page-chunk protocol re-run under
the fix reproduces every D26 number (D26's correction block), so only the clause numbers needed
revising.

**The pre-registered artefact check passed, and the pre-registered expectation was wrong.** The
fear was that finer chunks would inflate page recall by packing several chunks from one page into
the pool. Measured: the clause pool holds a median **49.5 distinct pages** of its 60 slots against
54.0 for page chunks, i.e. it covers *fewer* pages and still finds more gold ones, so the gain is
not slot-crowding. The expectation that 160-token windows would lose contract context (12–15/30)
was wrong in the other direction: identification rose from 22/30 to 24/30 at 60 slots. What the
smaller unit buys is a match at the clause's own granularity — a 510-token window averages the
governing-law sentence together with unrelated text, while a 160-token window can be mostly the
clause, so both signals rank it higher.

**Unverified / caveats.** One corpus, one gold set (n=30: one item is 3.3 points), one fusion
(RRF k=60), one embedder. Chunk sizes 160/40 were chosen to fit the budget, not tuned — but they
are a single point, and no other size was measured. The comparison with page chunks is at unequal
token cost by design (that is the hypothesis), so the *significant* evidence is the parity test,
not a win: clause@60 vs page@60 is a direction (p=1.0). Page-level only: no answer was generated at
the new default, so answer quality and citation usefulness at 50–60 clause passages are `TODO`,
and the free tier's 20 requests/day means a 30-item answer run still takes two days. Latency is not
measured under concurrency.

## D28 — Generation at the adopted 40-slot clause default: pre-registered
**2026-11-30, written before the first generation call at the clause default.** D27 adopted the
clause index and K=40 on retrieval evidence (16/30 pages at 6,164 median passage tokens) and
explicitly left answer quality at that default as `TODO`. This entry fixes the measurement before
any answer exists.

**Question.** Given the top 40 clause chunks instead of the gold page, does the same model and
prompt still answer? D24 measured the answer step with the gold page handed over: mean
`answer_span_f1` 0.7049 over 13 answered items, 10/13 graded hits, 13/13 cited the given page. The
new default is a retrieval setting, so the answer-side cost of retrieval error is what this run
prices.

**Protocol.** `run_eval --mode retrieval --chunk-table chunks_clause --k 40 --limit 20 --tag
clause40-answers` — the first 20 gold items (the exact subset of D24's oracle run), unscoped hybrid,
no rerank, `gemini-3.8-flash`, prompt `v1`, temperature 0, answer cache on. One day's free tier is
20 requests, so 20 items, and no item is attempted twice. If the 429 wall arrives early the run
stops answering and coverage below 1.0 is published as measured; a second attempt is a second day,
not a silent retry.

**Prompt-budget gate (found before the run; both values recorded, D20).** `build_prompt` caps
passage text at `MAX_CONTEXT_CHARS = 14,000` chars (~3.5k tokens), a constant written for k=8 page
chunks. Measured offline over the 20 items' top-40 clause hits: the full prompts are
**33,744–35,250 chars** (median 35,250), and the 14,000-char cap would deliver **19 of the 40
passages** (the 19th truncated). That is not the adopted default, so the cap is raised to
**40,000** chars before generating — the smallest round value covering the measured maximum, ~10k
tokens including labels, well inside the model's context window. This changes no retrieval number
and cannot affect k=8 prompts (median 1,273 passage tokens, ~5.1k chars); it is required for the
measurement to see the setting D27 adopted, and it is the value the API now uses.

**Metrics (definitions unchanged, D14/D20/D22).** `answer_coverage` over all 20; `answer_span_f1`
over answered; `answer_span_hit@0.5` over all 20 and over answered; `answer_citation_correct` over
all 20 and over answered (retrieval mode, so it measures finding the page, unlike the oracle's
13/13 "cited what it was given"); `grounded`; run-level input/output tokens; median generation
latency. Wilson 95% intervals on every rate, from the run file.

**Paired comparison, pre-specified.** `compare_answers` against
`docs/runs/20261129T134037Z-oracle20.json` on the items both runs answered: mean-F1 difference with
the 2,000-resample paired bootstrap, McNemar on the 0.5 hits, and per-item citation correctness.
The paired set is the intersection, never the 20-item set.

**Predictions, recorded so a surprise is visible.** (1) Oracle F1 ≥ clause@40 F1 on the paired
items, because oracle receives the gold page; (2) clause citation correctness well below the
oracle's 13/13 and consistent with the run's own `recall@40`, since citing the gold page requires
retrieving it; (3) coverage may be below 1.0 on provider failures, which is not evidence about the
model.

**Adoption/publishing rule.** No default changes here: D27's K=40 stands for better or worse.
Publish coverage with every rate, never quote an answered-only rate without the all-20 denominator,
and never merge these numbers with the oracle run's or with page-chunk runs. Replace the `TODO` in
`docs/results.md` only with measured values. If clause-context F1 falls short of the oracle by an
interval excluding 0, record it as the answer-side price of retrieval error (the gap between D24's
oracle and this run), not as a prompt defect; changing prompt or model would need its own
pre-registration.

**Not measured.** 30-item coverage (does not fit 20 requests/day), other K values for answers,
page-chunk generation on the same subset (a separate quota day), latency under concurrency,
human/legal review, and any paid-tier behaviour.

**Correction, 2026-11-30 (first attempt produced no answer; recorded before any result existed).**
The first run (`services/eval/runs/20261130T123335Z-clause40-answers.json`, copied to
`docs/runs/`) answered **0 of 20**: 7 items failed with `503 UNAVAILABLE` and the remaining 13
with `429 RESOURCE_EXHAUSTED`. The 429 body is the free tier's **per-minute** cap
(`generate_content_free_tier_requests, limit: 5`, "Generate content requests per minute limit
exceeded", "Please retry in 49.1s"), not the 20/day wall. The adapter retried each 503 three times
within seconds, so the run crossed 5 requests/minute, and it then treated every per-minute 429 as
the final daily quota and moved on. The adapter now retries a 429 after the provider's own delay
when its text does not say "per day", and never retries the daily wall; the total per call is
bounded (3 transient + 3 rate-limit, 6 attempts). This is a harness fix, not a change to the
metric or the run protocol. The failed attempt is committed with `answer_coverage = 0.0` because
that is the provider outcome measured, never an answer result; its retrieval block is real
(`recall@40` 8/20 on this subset) but is not the adopted 30-item number.

**Measured outcome (2026-11-30): no answer was produced, and the default is unchanged.** Both
attempts are committed because the provider outcome is the measurement:

| run file | requests | answered | outcome |
|---|---|---|---|
| `docs/runs/20261130T123335Z-clause40-answers.json` | 34 | **0/20** | 7 × `503 UNAVAILABLE`, each retried 3×; then 13 × 429 |
| `docs/runs/20261130T123759Z-clause40-answers.json` | 20 | **0/20** | 20 × 429, `limit: 20 ... per day ... retry in 19h22m` |

The free tier enforces **5 requests/minute as well as 20/day**, and failed calls count against the
daily allowance: attempt 1 made 34 generation calls (7 items × 3 retries + 13 × 1) and wrote no
answer, and attempt 2 then met the daily wall on all 20 items. So `answer_coverage = 0.0` describes
each attempt, not the model, and **no answer metric exists at K=40**; D24's oracle numbers remain the only answer measurement in the project. The first
attempt's retrieval block is real (`recall@40` 8/20 on this subset) but is a 20-item subset, not a
revision of D27's 30-item 16/30.

Two harness defects were measured and fixed, both before any answer existed:

1. **429s were all treated as the daily wall.** The first attempt's 429 was the 5/minute cap
   (`limit: 5`, "per minute", "retry in 49.1s"), but the adapter skipped 13 items that would have
   succeeded a minute later. It now retries a per-minute 429 after the provider's own delay, never
   retries one whose text says "per day", and bounds each call at 6 attempts.
2. **Retries spend the free tier's request allowance.** The eval now sets `max_attempts = 1`, so a
   20-item run cannot spend more than one of the day's 20 requests per item; the API keeps the
   retry budget.

The measurement is pre-registered and unrun, not abandoned: the allowance returns 2026-12-01
≈08:00 UTC, and the protocol in this entry is the command to run then.

**Second correction, 2026-11-30 (two defects an offline probe found before the rerun; no number
revised).** Both were exercised without an API call: a fake client raising the provider's real 429
and 503 bodies, with `time.sleep` recorded rather than performed.

1. **`max_attempts = 1` did not fail fast.** With one attempt the per-minute branch still slept the
   provider's own delay (measured: **50.1 s**) and then raised a generic
   `no response after 1 attempts: ...`; a lone 503 slept **4.0 s** for the same reason. The eval's
   one-shot mode therefore paid a minute's wait before reporting a per-minute cap, which is exactly
   the case it was set to one attempt to avoid. The adapter now raises immediately whenever no
   attempt remains, so a one-shot call names the provider error on its first reply; a 503 under the
   full budget still retries (3 calls, 4 s then 8 s), a per-minute 429 under a multi-attempt budget
   still retries after the provider's delay, and the daily wall is still final on the first call.
   The API keeps the full budget unchanged.
2. **The prompt budget did not cover the API's `MAX_K = 60`.** The cap raised to 40,000 chars was
   sized on the 40-slot default only. Measured offline at k=60 over the 30 gold items:
   **50,647–52,244 chars** (median 51,445, ~15k tokens), so 40,000 delivered **53–55 of 60
   passages** while the run still reported 60 hits — the same silent truncation the 14,000-char cap
   caused at k=40. `MAX_CONTEXT_CHARS` is now **56,000** chars (old 40,000 → new 56,000), the
   smallest round value above the measured k=60 maximum. Post-fix the probe delivers **60 of 60**
   at both k=40 (33,744–35,250 chars) and k=60; k=8 prompts (~5.1k chars) are unchanged, and no
   retrieval or answer number moves because none was produced at either cap.

**Third attempt, 2026-12-02 (allowance had reset; still no answer).** The pre-registered command
ran once at 13:37 UTC (`services/eval/runs/20261202T133707Z-clause40-answers.json`, copied to
`docs/runs/`). Every item made one generation call (`max_attempts = 1`; cache 0 hits, 20 misses),
and no item returned an answer: **19 × `503 UNAVAILABLE`** ("This model is currently experiencing
high demand") and **1 × `429 RESOURCE_EXHAUSTED`**, the free tier's **5/minute** cap (`limit: 5`,
"Please retry in 58.5s"), not the daily wall. The run took 214.2 s. `answer_coverage = 0.0`
again, so **no answer metric exists at K=40**.

The retrieval block on this subset is real: `recall@40` 0.4 (8/20), `doc_recall@40` 0.7 (14/20),
`page_or_adjacent@40` 0.5, `identified@40` 14, `clause_recall_given_contract@40` 0.5714,
`MRR@40` 0.1253, `page_miss_but_doc_hit` 6, median `retrieval_ms` 4,217. It reproduces attempt
1's 8/20 and does not revise D27's 30-item 16/30.

**Restriction.** The 20 failed calls are the day's allowance (failed calls count, as attempt 2
showed), and 19 of them were provider 503s on a single attempt. A usable run needs a day when the
model is available and the allowance is unspent, or a paid key. This attempt is provider evidence
and must not be quoted as answer quality.

**Fourth attempt, 2026-12-02 (later the same day).** A one-item probe of the pre-registered
command (`--limit 1`) was run to re-check whether the daily allowance had reset. It did not:
the single generation call returned **`429 RESOURCE_EXHAUSTED`** ("You exceeded your current
quota, please check your plan and billing details"). The key authenticates (the call reached
the quota check rather than failing on the key), but the allowance is spent for the day.
Retrieval on that item succeeded (`recall@40` 1.0), so the probe consumed one retrieval's
worth of DB work and one failed generation call. No run file was retained (the one-item
probe is not a measured run). **Restriction stands:** generation at k=40 needs an unspent
daily allowance or a paid key; the allowance resets on the provider's daily cycle.

## D29 — Retrieval latency under concurrency at the clause k=40 default: pre-registered
**2026-11-30, written before the measurement ran.** Every retrieval number in this project is
single-threaded, so `docs/results.md` has carried "latency percentiles under concurrency: `TODO`"
since the first run. Generation is quota-blocked, so this is the retrieval-only TODO that can be
closed with no API call and no key. It measures the adopted default (`chunks_clause`, hybrid,
k=40) and changes no code path: `packages.core.retrieve.retrieve` is called exactly as `/ask`
calls it (D4).

**Question.** At the product's default depth, what are p50/p95 retrieval latencies with 1, 2, 4 and
8 requests in flight, and does concurrency buy throughput or only queueing?

**Metric definitions (fixed before the run).** One *request* is one call to
`retrieve(question, k=40, retriever="hybrid", table="chunks_clause")`, including query embedding
and the Postgres round trip(s); it excludes any generation. `latency_ms` is wall-clock
`perf_counter` around that call. **Percentiles are nearest-rank on the sorted sample** —
`p = sorted[ceil(p/100 × n) − 1]` — with no interpolation, so every published percentile is an
observed request. `throughput_rps = ok_requests / wall_seconds` for the configuration.
`equivalence_rate` is the share of requests whose `chunk_id` sequence equals the serial baseline
for that question.

**Protocol.** The 30 frozen gold questions (`datasets/gold-extractive.jsonl`, hash-checked), each
asked `--reps 3` times per configuration: **90 requests per configuration**, fixed work so
throughput is comparable across worker counts. Workers `W ∈ {1, 2, 4, 8}`; two connection arms:

- **`reused`** — each worker opens one connection and reuses it for all its requests (the shape of a
  warm connection pool);
- **`per_request`** — a connection is opened and closed per request, which is what `/ask` does
  today (`services/api/app.py: get_conn`).

Both arms run every W. The embedder is warmed (`retrieve.warm()`) and 5 requests per arm are
discarded before measurement. Every measured request is compared against a serial baseline
collected first (one pass, all 30 questions, one connection); the baseline pass is not part of any
latency sample.

**Invalidation rule.** If any measured request returns a chunk list that differs from its serial
baseline, the comparison is not a latency measurement of a stable system and **no latency number is
published** — the run file is reported as a defect measurement instead. Errors are recorded per
request and never dropped; a configuration with errors reports its error rate beside its
percentiles.

**Pre-registered readings** (what the numbers will be taken to mean, decided now):

1. If `throughput(W=4) / throughput(W=1) < 2`, capacity is not worker-limited on this host
   (CPU-bound embedding, the GIL, or one database endpoint), and raising the API's thread/worker
   count would not raise throughput.
2. If the `per_request` p50 exceeds the `reused` p50 by more than 2× at the same W, connection
   setup dominates the request and pooling is the first lever, ahead of anything in the query.
3. If `p95 / p50` within one configuration exceeds 3, the tail is unstable on this link, and the
   p50 alone is not a service level.

These are readings, not an adoption rule: no retrieval change is proposed here, so nothing is
"adopted" or "rejected" on this run.

**Caveats, fixed before measuring.** One Windows host, CPU-only `bge-small-en-v1.5`, Neon free tier
over the public internet: absolute values are this machine's and this link's, not a deployment's.
The measurement is in-process (no uvicorn, no HTTP), so it excludes server-side framework overhead
and network from client to API. No generation is timed, so this says nothing about the user-facing
wait, which is dominated by generation (medians 64 s at k=8 and 183 s oracle). The cache is not
involved; retrieval has none.

**Reproduce (no API key, no quota).** `uv run python -m services.eval.run_latency` writes
`services/eval/runs/<stamp>-latency40.json`; the published copy is committed under `docs/runs/`.

### D29 amendment — equivalence criterion, written before the re-run
**2026-11-30.** D29 above made **exact chunk-id sequence** equality the invalidation test. The
first full run (720 requests, 0 errors, wall 1006.0 s) failed that test on **one** request
(`reused`, W=4, `g010`, rep 0): it returned the same passages in a different order. Judged by the
rule as written, its numbers were never published; the file stays in the gitignored
`services/eval/runs/` directory and is not quoted anywhere.

The difference was investigated before it was restated, because either answer — "the retriever is
unstable, stop" or "ordering does not matter, publish" — is a claim that has to be earned:

- **The known form is order-only, and it is a tie at the fusion boundary.** RRF sums are exact
  rationals, so ties are common, and `_rrf_fuse` preserves insertion order, which comes from the
  dense and lexical pools. A pgvector HNSW scan can return exactly tied rows in either order, so
  fused ties reorder without changing *which* passages were retrieved. The affected item was
  re-probed serially and at W=4 and reproduced identically.
- **The query embedding is not a source of drift.** 40 concurrent `embed_query` calls per question
  from two threads produced exactly one digest each, identical to the serial digest.
- **The pooled connection is a plausible but unobserved risk, now recorded.** The DSN is Neon's
  `-pooler` endpoint, and `ensure_ef_search` sets a *session* GUC (`set_config(..., false)`) in a
  different autocommit statement from the search that needs it — the one arrangement where a
  transaction pooler could drop it and silently shrink the dense pool from 50 rows to pgvector's
  default 40. 100 fresh-connection checks under 4 threads read back `hnsw.ef_search = 50` and got
  50 dense rows **100/100**, so the race did not occur in this measurement; it stays a latent
  defect of a session-scoped GUC behind a transaction pooler.
- **A residual, rare difference remains unexplained.** About 200 further requests produced **one**
  request whose chunk *set* differed, not reproducible when targeted. The run file now records a
  chunk-id hash per request beside its baseline's hash, so any such request is identifiable after
  the fact.

**Amended rule.** A run is valid when it has zero errors and **every** measured request returns the
same chunk-id *set* as its serial baseline, with a tolerance of at most 1% of requests differing
(7 of 720): a system that answers 99% of identical questions with identical passage sets is stable
enough to time, and one that does not is genuinely changing and is not published. `equivalence_rate`
(published as `set_equivalence_rate`) is set equality and remains the enforced criterion;
`order_equivalence_rate` is reported beside it but never enforced. The verdict is computed once,
over all requests: a configuration holding more than 1% of a run's differing requests is not by
itself an invalid configuration, so no per-configuration `valid` flag is published. Every differing
request is named in the console output and carried in the run file with both hashes. A run whose
set-equivalence rate is below 1.0 is published **with** that rate, never rounded up.

Everything else in D29 — metric definitions, protocol, pre-registered readings, caveats — stands
unchanged, and the first run's invalidation stands.

### D29 post-run finding — the 1% band was a real defect, and it is named
**2026-11-30, after the run, before publication.** The published run
(`docs/runs/20261130T165909Z-latency40.json`) is valid under the amendment above: 720 requests, 0
errors, **715/720 (99.31%) identical chunk sets**. The five that differed were investigated rather
than absorbed by the tolerance, and the amendment's fourth bullet ("the pooled connection is a
plausible but unobserved risk") is now an observation — it is the cause.

- The gold set asks only two distinct questions (15 + 15 items share a text), and each differing
  request returned a *second, stable* result for its own question, so the question and the
  harness were ruled out.
- The query embedding is stable: 240 concurrent encodes of one question from 8 threads produced one
  digest, identical to the serial digest.
- The effective dense pool depth varies. `ensure_ef_search` sets `hnsw.ef_search` as a **session**
  GUC (`set_config(..., false)`) in a separate autocommit statement from the scan, against Neon's
  **`-pooler`** endpoint. Session state does not reliably follow the client connection: a "fresh"
  connection read back `hnsw.ef_search = 50` left behind by another connection, and one of the two
  alternative result sets is produced **exactly** by a 40-deep dense pool (pgvector's default)
  while the fused top-40 changes again at 55–60.

Consequence for this decision: the 1% tolerance is not slack for sloppy measurement, it is the
measured size of a **retrieval defect at the adopted default** — a request can silently scan a
40-row pool instead of the 50 the hybrid protocol asks for, which is a quality problem, not a
timing one (fewer rows is less work, so no latency number is inflated). It is recorded in
`docs/results.md` and `docs/progress.md` §7 as a known defect.

The fix is a code change and was deliberately **not** made here, because this run measures the code
as it stands: make the setting transaction-local — `SET LOCAL hnsw.ef_search` inside the same
transaction as the scan — so the value cannot be separated from the statement that needs it. That
change costs an explicit `BEGIN`/`COMMIT` per retrieval on an autocommit connection and would move
the published latencies, so it needs its own pre-registered run rather than a silent edit.

---

## D30 — `hnsw.ef_search` made transaction-local, and re-measured under concurrency

**2026-12-01, pre-registered before the run.** D29's published run found that 5 of 720 requests
(0.69%) returned a different chunk *set* than the serial baseline, because `ensure_ef_search`
set `hnsw.ef_search` as a **session** GUC (`set_config(..., false)`) in a separate autocommit
statement from the scan, behind Neon's transaction pooler: the value did not reliably follow the
connection, so a request could silently scan pgvector's default 40-row pool instead of the 50 the
hybrid protocol asks for.

**Fix.** `packages/core/db.py`: `ensure_ef_search` is now a context manager that opens a
transaction on the otherwise-autocommit connection and issues `set_config('hnsw.ef_search', %s,
true)` (transaction-local) in the same transaction as the scan it governs. The three callers
(`db.search`, `db.document_dense_scores`, `db.candidate_dense_ranked`) run their SELECT inside
that transaction. No other retrieval behaviour changes; the value can no longer leak across pooled
connections or outlive the statement that needs it.

**Cost of the fix, stated up front.** Every dense scan that needs the cap now pays one
`BEGIN`/`COMMIT` on an autocommit connection (previously the SET and the SELECT were each their own
autocommit transaction, so the scan already committed; now the SET and the SELECT share one). The
published latencies are therefore expected to move, and this run is the measurement of the fixed
code path, not a re-quote of D29's numbers.

**Protocol.** Identical to D29: 30 frozen gold questions, `--reps 3`, `W ∈ {1, 2, 4, 8}`, two
connection arms (`reused`, `per_request`), warm embedder, 5 discarded warm-up requests per arm, a
serial baseline pass that is not sampled, `chunks_clause`, hybrid, k=40. No API call, no quota.

**Invalidation rule (carried from D29 amendment).** Zero errors and at most 1% of requests with a
different chunk *set* than the serial baseline. Order equality is reported, never enforced.
Because the fix removes the only identified cause of set differences, the expectation is that the
set-equivalence rate is at or above the tolerance; if it is not, the run is published as a defect
measurement and the remaining cause is investigated before any number is quoted.

**Pre-registered readings (same as D29).**
1. If `throughput(W=4) / throughput(W=1) < 2`, capacity is not worker-limited on this host.
2. If the `per_request` p50 exceeds the `reused` p50 by more than 2× at the same W, connection
   setup dominates.
3. If `p95 / p50` within one configuration exceeds 3, the tail is unstable on this link.

**Caveats, carried from D29.** One Windows host, CPU-only `bge-small-en-v1.5`, Neon free tier over
the public internet: absolute values are this machine's and this link's. In-process (no uvicorn,
no HTTP); no generation timed. The fix adds a transaction per dense scan, so absolute latencies
are not directly comparable to D29's; only D30's own numbers are published as the fixed-path
measurement.

---

## D31 — One connection pool on the API path, measured over HTTP under concurrency

**2026-12-01, pre-registered before the run.** `/ask` opened a database connection per request
(`services/api/app.py::get_conn` calling `db.connect()`), which is the `per_request` arm D29/D30
measured: at k=40 its p50 was 1.72× the reused-connection p50 at W=1 (4,245.3 vs 2,461.4 ms in
D30). The API therefore paid a Neon connect + TLS handshake on every question.

**Change.** `services/api/app.py` opens one `psycopg_pool.ConnectionPool` in the FastAPI lifespan
(`min_size=2`, `max_size=10`, `timeout=30 s`, connections `autocommit=True`) and `get_conn` yields a
pooled connection, returning it after the response. `CLAUSELENS_DB_POOL=0` preserves the old
per-request path so both arms run the same code and the same HTTP layer.

**Protocol.** 30 frozen gold questions × `--reps 3` = 90 requests per configuration, W ∈ {1, 2, 4,
8}, two arms (`pool`, `no_pool`), `POST /ask` over HTTP against a real uvicorn process on
127.0.0.1, generation disabled (`GEMINI_API_KEY` empty), warm embedder, 5 discarded warm-up
requests per arm, a serial baseline pass per arm that is not sampled, `chunks_clause`, hybrid,
k=40. No API call, no quota. Client wall time (`http_ms`) and the server's `retrieval_ms` are
recorded separately; percentiles are nearest-rank.

**Invalidation.** Zero request errors and at most 1% of requests with a different chunk set than
that arm's serial baseline (D29's amended rule). Order equality is reported, never enforced.

**Pre-registered reading.** At W=1 the `pool` arm's `http_ms` p50 is **lower** than the `no_pool`
arm's. The gap is expected to be smaller than D30's 1.72× in-process ratio because HTTP overhead
is common to both arms; the sign, not the exact size, is the claim. At W=2/4/8 the `pool` arm must
not be slower than `no_pool`; if it is, the run is published as a negative result and pool
sizing/queueing is investigated before any claim is made.

**Comparison against D30.** The within-run `pool` vs `no_pool` difference is the causal estimate.
D30's in-process `reused`/`per_request` arms are cited as the reference shape, not as a
like-for-like speedup: this run adds the HTTP layer and the pool's own checkout/return.

**Caveats.** One Windows host, CPU-only embedder, Neon free tier over the public internet; one
uvicorn worker; the HTTP client keeps one connection per worker so the variable is the server's DB
connection, not the client's TCP setup; no generation timed; n=90 per configuration.

**Result (2026-12-01, after the run).** 720 requests, 0 errors, 0 differing sets; both arms valid.
The pool's `http_ms` p50 was lower at every W: 1,962.8 vs 4,194.0 ms at W=1 (0.47), 1,745.0 vs
3,475.9 at W=2 (0.50), 1,868.7 vs 3,297.4 at W=4 (0.57), 2,300.9 vs 4,334.9 at W=8 (0.53). The
server `retrieval_ms` p50 was within 12% across arms, so the gain is connection acquisition, not
retrieval. The pre-registered gap was expected to be smaller than D30's 1.72× in-process ratio; it
was larger (1.76-2.14×). Published run: `docs/runs/20261201T143118Z-api-latency40.json`.

---

## D32 — Citation faithfulness: does a cited passage support each answer sentence?

**2026-12-01, pre-registered before the re-grade.** `grounded` only checks that a cited rank was
among the passages sent (`packages/core/generate.py`), and `answer_citation_correct` only asks
whether the cited page is the gold page. Neither answers the question a reader asks of a
citation: *does this passage actually support the sentence next to it?* The answer runs store the
answer text, the cited ranks and the chunk ids, so this can be re-derived offline -- no
generation, no retrieval, no quota.

**Definition.** For every stored answer with text:

1. Split the answer into sentences with a fixed regex: break after `.`, `!` or `?` when the next
   non-space character begins a sentence, and treat each ` - ` bullet as its own unit (the
   model's list answers are separate claims, not one sentence). Hyphenated words have no spaces
   and are not split. Every unit is written to the report verbatim.
2. For each sentence `s` and each cited rank `r` in the stored `cited_ranks`, fetch the text of the
   passage at rank `r` from the run's chunk table by `chunk_id` (run files keep ids, not text) and
   score the pair `(s, passage_r)` with the cached cross-encoder
   **`BAAI/bge-reranker-base`**: query = answer sentence, document = passage, CPU, batch 8,
   `max_length=512`. The score is the model's sigmoid relevance; higher means the passage is more
   responsive to the sentence. The answer sentence is the query because a cross-encoder expects
   `(query, document)`.
3. A sentence is **supported** when the maximum support score over the answer's cited passages is
   at least **0.5**. The threshold is fixed before any number is looked at.
4. Report three rates, all over **answered** items (an item with no answer has no sentences; the
   answered/total count is printed beside every rate):
   - `citation_sentence_support_rate` = supported sentences / all sentences;
   - `citation_answer_support_rate` = answered items whose every sentence is supported / answered
     items;
   - `citation_pair_support_rate` = (sentence, cited passage) pairs at or above 0.5 / all pairs
     (secondary: a model that cites six passages when one supports the sentence has a high
     sentence rate and a low pair rate).

   `answer_span_f1` is re-derived on the same answers from the frozen gold with the existing D22
   metric, so the two numbers share a denominator.

**Population.** The two existing runs with answers: `20261128T195209Z-answers.json` (12/30
answered, k=8) and `20261129T133715Z-oracle20.json` (13/20, oracle). The cache replay
`20261129T134037Z-oracle20.json` contains the same 13 answers and is not a second sample; it is
not scored separately. The two clause k=40 answer runs answered 0 items, so their faithfulness
rate is undefined (0/0), not zero.

**Verifier amendment before the final measurement.** Three passes were tried and the first two
were discarded: (1) a whole passage with an NLI xsmall model scored a direct Nevada-law quote
**0.1385** against the page chunk; (2) splitting the passage into sentences, then into two-sentence
windows, still scored the exact containing sentence only **0.06-0.37** because the answer's "Under
Section 9.11" prefix is not entailed. The same pairs score **0.71-1.00** with the cached
`BAAI/bge-reranker-base` cross-encoder, and an unrelated pair scores **0.00004**. The adopted
verifier is therefore a cross-encoder support score, not NLI entailment: it measures whether the
passage is responsive to the sentence, not logical proof. The discarded passes are not published.

**Validity and limits.** A cross-encoder relevance score is a proxy, not a lawyer: it can score a
topically related passage highly even when the sentence overstates, negates or adds a condition,
and it is not a proof of entailment. The check is conservative in the citation dimension -- one
cited passage must support the sentence by itself; the union of cited passages is not used as a
premise. The sentence splitter is regex-based and can split an abbreviation before a capitalised
word; every split is published so a reader can audit it. The metric is a **diagnostic reported
beside `answer_span_f1`**, never a replacement for it and never legal correctness. No retrieval or
generation change follows from it.

**Result (2026-12-01, after the re-grade).** 2026-11-28 k=8 (12/30 answered): `answer_span_f1`
0.1834, sentence support **17/53 = 0.3208**, answer support **0/12**, pair support 17/326 =
0.0521. Oracle (13/20): `answer_span_f1` 0.7049, sentence support **14/20 = 0.7000**, answer
support **8/13 = 0.6154**, pair support 14/21 = 0.6667. The k=8 answers are largely refusals or
negative claims; a passage-support score cannot support an absence claim, so 0/12 fully supported
is honest but not a retrieval verdict. With the gold page, 8/13 answers are fully supported; 5
answers still contain an unsupported sentence (`g012`'s "do not specify" and several two-sentence
answers). The clause k=40 runs answered 0 items, so their rate is undefined (0/0). Published
report: `docs/runs/20261201T161929Z-citation-faithfulness.json`.

## D33 — Gold set expanded beyond two clause types

**2026-12-02, deliberate rebuild (D8).** The gold set was frozen at two clause types
(`governing_law`, `termination_for_convenience`), 30 items, 15 per type. Every published
retrieval and answer number is therefore a statement about those two clauses only. This entry
records the deliberate rebuild that adds four clause types so the benchmark covers liability,
change-of-control, intellectual property and non-compete clauses as well.

**Clause types (6, round-robin, 5 items each, 30 total).**
- `governing_law` (48 located candidates)
- `termination_for_convenience` (18)
- `cap_on_liability` (65)
- `change_of_control` (26)
- `ip_ownership_assignment` (28)
- `non_compete` (16)

Selection: `datasets/build_gold.py` `CLAUSES` extended; `order` extended to all six slugs;
round-robin unchanged, so each type gets 5 of 30. Two spans were unlocated
(`fusemedicalinc` non-compete, `kitovpharmaltd` change_of_control, both `answer_too_short`)
and are counted, not dropped.

**Result.** New gold file: `datasets/gold-extractive.jsonl`, 30 items,
sha256 `86197ff16ecb7148c2198ef97c3bf3753356e7efddf299dc29a0b7493689e586`,
manifest updated. `services.eval.check_gold` passes.

**Consequence.** The gold hash changed, so the eval runner now refuses the old gold file and
accepts only this one. All prior run files remain as historical evidence against the two-type
gold set, but their metrics are not directly comparable to runs on this gold set: a retrieval or
answer number must state which gold version it was measured on. No retrieval, generation or
answer code changed; only the evaluation set and its manifest entry.

## D34 — Span-level retrieval metric and a failure taxonomy for the misses

**2026-12-03, diagnostic definitions fixed before any span number was measured.** `recall@k` asks
whether a retrieved chunk cites the gold *page*. That is satisfiable by any chunk from the page,
including boilerplate, so at 11/30 it cannot say which fix the remaining 19 items need: a better
contract ranker, a different chunk window, or a gold set whose annotations do not match the
extracted text. Two additions answer that without spending provider quota.

**Span metric.** A gold item's `expected_text` is the annotated clause. Chunks are exact
substrings of the page text (`services/ingest/chunk.py`), so a chunk either carries the clause or
it does not; there is no paraphrase to grade. The comparison uses the same `normalise` the gold
locator used.

- `span_rank` — 1-based rank of the first retrieved chunk whose normalised text contains the whole
  normalised span; `None` when no returned chunk does.
- `span_recall@k` — share of items whose `span_rank` is `<= k`.
- `span_mrr@k` — mean `1/span_rank`, absent or beyond `k` counting 0.
- `span_coverage@k` — mean over items of the largest share of the span's tokens, in order (LCS),
  carried by one retrieved chunk. Graded diagnostic, never a hit.
- `span_recall_given_doc@k`, `span_recall_given_page@k` — span recall among items whose contract,
  or whose page, was in the top k. These separate "wrong agreement" from "right page, wrong text
  on it".

`span_recall@k` is bounded by a **chunking ceiling**: a span that no single chunk of the gold
contract contains cannot be retrieved at any k. The ceiling is measured, not assumed, and must be
reported beside every span number.

**Taxonomy.** `services/eval/diagnose_spans.py` checks each gold span against the run's chunk
table and assigns one bucket per item, first match wins, ordered by which fix would help:

| bucket | condition | next fix |
|---|---|---|
| `span_hit` | a span-bearing chunk is in the top k | none |
| `gold_span_absent` | span in no chunk and in no page text | gold set / extraction |
| `page_boundary` | a long prefix on the expected page and a long suffix on the next | chunking: windows never cross pages |
| `chunk_boundary` | span on one page, split between windows | chunking: window size / overlap |
| `wrong_contract` | span is in one chunk, contract not in the top k | stage 1: identification |
| `contract_crowding` | contract in the top k, its span chunk is not | stage 1: the contract ranked too late |

Page text is reconstructed by merging each page's overlapping windows (`merge_windows`); a naive
concatenation inserts a backwards jump at every window seam and falsely reports an absent span.
`contract_crowding` is deliberately not called a chunk-ranking defect: the pool is exactly k, so
reordering those k slots trades one contract's chunk for another's. A scoped run is the probe —
an item that is a span hit with the contract known entered the list too late.

**Validity and limits.** Both are lexical checks on the extracted text: a gold span that differs
from the PDF wording scores as absent even when a reader would call it the same clause, and a span
longer than one window is unretrievable by construction. `span_coverage` uses LCS, which counts
out-of-order token matches, so it is a diagnostic only. The taxonomy reads the run's own chunk
table and top-k, so it describes that run rather than re-running retrieval.

**Result (k=40, six-type gold set).** Unscoped: `span_recall@40` 0.2000 (6/30), `span_mrr@40`
0.0722, `span_coverage@40` 0.5229. Chunking ceiling 24/30 = 0.8000. Scoped: `span_recall@40`
0.8000, `span_mrr@40` 0.3092, `span_coverage@40` 0.9554 — the ceiling exactly, with page recall
1.0000. Taxonomy of the unscoped misses: 18 stage 1 (6 `wrong_contract`, 12
`contract_crowding`), 6 chunking (5 `chunk_boundary`, 1 `page_boundary`), **0 `gold_span_absent`**.
All 18 stage-one items are span hits when the contract is known; none of the 6 chunking items are.

**Consequence.** The gold set is not the blocker. Chunking is a hard 6/30 cap on span recall and
is independent of retrieval; it is the only reason scoped span recall stops at 0.8. The other
18/30 need stage one. No retrieval, chunking or gold-set change follows from this entry: it
replaces the assumption behind the previous two-stage work with a measurement.

## D35 — Page-crossing chunk windows: built, measured, not adopted

**2026-12-03.** D34 named the page break as one of the six chunking causes and set a ceiling of
24/30 (0.8000). This entry records the page-crossing variant, the run, and why the variant is not
adopted.

**What was built.** `chunk_pages_across_breaks` joined the pages of one document with a newline and
cut windows from the whole stream. Window size and overlap were unchanged (160 tokens, 40 tokens).
The minimum-size floor was applied per document, not per page, so it removed only a document's
trailing window. 1,170 of the 4,716 windows (24.8%) carried text from two pages. The corpus was
`chunks_pagecross`, and `--windows-cross-pages` made `services/eval/diagnose_spans.py` check the
span against the merged document text, because page text cannot be rebuilt from a window that
carries two pages. **The variant was removed from the tree after this measurement**; it is
reproducible from commit `b4510d8`, and only the run files and this entry remain.

**Acceptance rule, fixed before the run.** The gold set, retriever, pool depth (50) and k (40) stay
the same. Adopt the variant only if the chunking ceiling and `span_recall@40` both rise.

| metric (k=40, unscoped) | `chunks_clause` (D34) | `chunks_pagecross` |
|---|---|---|
| chunks / windows that cross a page | 4,657 / 0 | 4,716 / 1,170 (24.8%) |
| chunking ceiling (`span_in_one_chunk`) | 24/30 = 0.8000 | **21/30 = 0.7000** |
| `span_recall@40` | 6/30 = 0.2000 | **7/30 = 0.2333** |
| `span_mrr@40` | 0.0722 | 0.0843 |
| `span_coverage@40` | 0.5229 | 0.5396 |
| page `recall@40` | 0.3667 | 0.3000 (not comparable) |
| `doc_recall@40` | 0.7667 | 0.6000 |

**Result: the rule fails.** The ceiling falls by three items. Chunk text was checked directly in
both tables: g022 gained containment; g006, g007, g029 and g030 lost it. The four lost spans are 35
to 82 words, longer than the 40-token overlap (about 30 words), so the new seam can cut them. The
page corpus placed those windows well because every page restarts a window at its first word. g017,
the one page-boundary item, now has its span in the merged document text but still not in one window
(74 words, coverage 0.9054), so the page break was not its only cause.

**Second cost: page attribution.** `page` is the page of a window's first word, so 64 of the 1,025
pages (6.2%) hold no window start and no hit can cite them; the clause corpus leaves 1 such page.
The count is the distinct `(doc_id, page)` pairs in the corpus. Page-based `recall@40` on this
corpus therefore undercounts. The drop from 0.3667 to 0.3000 mixes that undercount with a changed
chunk set and must not be read as a retrieval regression.

**Decision.** Keep `chunks_clause` as the index. Do not adopt page-crossing windows. The remaining
six ceiling items are window-alignment items, so the next chunking lever is window size or overlap,
not page boundaries.

## D36 — Wider window overlap: the ceiling clears 24/30, the page metrics do not

**2026-12-03.** D35 left window size or overlap as the next chunking lever. This entry tests
overlap with every other setting fixed.

**What was built.** The same page-window chunker, the same 160-token window, overlap 120 tokens
instead of 40. Value rule, fixed before the run: a span fits inside one window whenever its token
length is at most the overlap, and the four spans the 40-token overlap cuts are 62 to 86 words
(about 83 to 116 tokens), so 120 is the smallest round overlap above all four. The corpus is
`overlap120-chunks.jsonl`, the table `chunks_clause_ov120`: 12,214 windows (2.6× the clause corpus),
1,921,284 indexed tokens (2.7×), 0 windows over the token ceiling, 1 page lost to the size floor
(the same page as the adopted corpus).

| metric (k=40, unscoped, hybrid, pool 50) | 160/40 (D34) | **160/120** |
|---|---|---|
| chunking ceiling (`span_in_one_chunk`) | 24/30 = 0.8000 | **28/30 = 0.9333** |
| `span_recall@40` | 6/30 = 0.2000 | 9/30 = 0.3000 |
| `span_mrr@40` | 0.0722 | 0.0996 |
| `span_coverage@40` | 0.5229 | 0.5543 |
| page `recall@40` | 0.3667 | 0.3000 |
| `doc_recall@40` | 0.7667 | 0.6333 |

**Paired test.** Span hits gained g011, g016, g022 and g025; lost g021; exact McNemar p = 0.375.
Page-level, the overlap corpus is worse on both measures: contract hit 23/30 to 19/30 (McNemar
p = 0.2888) and clause page 11/30 to 9/30 (p = 0.4795). No paired difference is significant, and
the two page measures move down together.

**Why the ceiling stops at 28.** g023 (133 words) and g024 (217 words) are longer than a 160-token
window, so no window of this size can carry them. 28/30 is the maximum for this window size, not a
limit of the overlap.

**Decision.** Do not adopt the 120-token overlap. The ceiling requirement is met, but a 2.6× index
buys no supported recall gain and the page-level numbers fall. Next chunking test: a larger window
(the only way to reach g023) or a cut at clause boundaries, scored on page and span metrics together.

**Measurement defect found and fixed.** With a 120-token overlap the taxonomy's page-text merge
capped the seam at 600 characters, below the ~660 characters of overlap, so it left duplicate text
at each seam and reported g024 as `gold_span_absent`. `SPAN_OVERLAP_CHARS` is now 1200 (a 160-token
window is at most ~1,040 characters). After the change the clause-corpus taxonomy reproduces its
committed items and summary exactly, so no earlier number moves.

**Scoped confirmation (same day).** With the contract known, the 160/120 corpus retrieves 23/30
spans (0.7667) against 24/30 (0.8000) for 160/40, with `span_mrr@40` 0.4388 against 0.3092 and page
recall 0.9667 against 1.0000. Five spans exist in the corpus but rank beyond the contract's own top
40 chunks. The extra ceiling is therefore not reachable by chunk ranking, which closes the chunking
question: the wider overlap is rejected on scoped evidence, not only on the unscoped trade.

## D37 — Stage one is dense-dominant and at its signal ceiling; re-weighting is not the lever

**2026-12-03.** With chunking closed (D36), the remaining misses are stage-one misses: 18 of 30 on
the adopted corpus (D34), 19 of 30 on the 160/120 corpus, where `wrong_contract` 10 and
`contract_crowding` 9. This entry asks whether a different fusion of the two stage-one signals
places the gold contract in the candidate list more often.

**Method.** `services/eval/diagnose_stage1.py` scores every contract with both signals over the
whole 50-contract corpus (`DOC_POOL` is 50, so no contract is excluded before ranking), then
records the gold contract's rank under the adopted RRF and five variants. It reads no chunk
results, so it measures ranking only. Corpus: `chunks_clause` (the adopted index).

| variant | @5 | @10 | @20 | @30 | @40 |
|---|---|---|---|---|---|
| RRF 1:1 (adopted, D21) | 9 | 13 | **19** | 25 | 26 |
| dense only | 3 | 8 | 19 | 25 | 26 |
| lexical only | 6 | 6 | 7 | 8 | 8 |
| RRF 2:1 dense | 9 | 13 | 19 | 24 | 26 |
| RRF 3:1 dense | 7 | 13 | 19 | 25 | 26 |
| RRF 1:2 dense | 8 | 13 | 19 | 25 | 25 |
| best of dense or lexical (oracle) | 9 | 13 | 19 | 26 | 26 |

**Findings.**

1. **No variant changes the top-20 count.** Every fusion gives 19/30; the oracle best-of also gives
   19/30. Re-weighting the two signals is not a lever.
2. **The lexical signal is mostly absent.** A whole-document `tsquery` returns a match for 9 of 30
   questions, so RRF is dense-only for 21/30 items by construction. Its value is confined to the
   top of the list (lexical-only ranks six items in the top 5).
3. **The ranking is mid-table, not random.** 19 items are in the top 20, 6 more in 21-30, 1 in
   31-40, and 4 at 41-50. The median dense rank is 17. The candidate cutoff at N=20, not the
   fusion formula, is what excludes the 11 items that stage one already places in the top 50.
4. **Stage-one evidence does not match the chunk evidence.** Stage one knows the contract for 26/30
   within 40 contracts, while unscoped chunk retrieval finds the gold page for 11/30. The loss is in
   stage two's allocation of the fixed 40-chunk budget across contracts, not in identification.

**Decision.** Do not change the stage-one fusion. It is dense-dominant, and every variant ties at
the cutoff that matters. The next stage-one work must add a signal the current pipeline does not
have (contract metadata such as party or defined terms, or a document-level text embedding), and the
next stage-two work should allocate the chunk budget per candidate contract rather than ranking all
candidates' chunks in one pool — which is the D23 drill-down question, now with stage-one ranks
showing why it matters.

**Count note.** The 19 stage-one misses quoted above come from the 160/120 taxonomy; the adopted
corpus has 18 (D34). Both diagnostics here read `chunks_clause`.

## D38 — A fixed chunk quota per candidate contract: contract coverage rises, span recall falls

**2026-12-03.** D37 measured that stage one places 26 of 30 gold contracts in its top 40, while the
pooled stage two converts this to 6/30 span hits. This entry asks whether a fixed chunk quota per
candidate contract converts stage-one coverage into more span hits at the same 40-slot budget.

**Method.** `retrieve_quota` (`packages/core/retrieve.py`) drills every stage-one candidate, then
fills the k slots round-robin: rank 1 of every candidate first, then rank 2, and so on. No contract
contributes more than Q chunks. `run_eval --candidate-quota Q` selects this path; it requires
`--candidate-docs` and is refused with `--rerank`. All arms: `chunks_clause`, k=40, hybrid
retrieval, `--no-generate`, 30 items. `identified` is the number of items whose gold document
appears in the returned chunks (`doc_recall@40` × 30).

| arm | candidates | stage-two rule | recall@40 | doc_recall@40 | identified | MRR@40 | span_recall@40 | span_MRR@40 | span_coverage@40 |
|---|---|---|---|---|---|---|---|---|---|
| pooled N=20 (D21, current) | 20 | pooled | **0.4000** | 0.6333 | 19 | 0.1038 | **0.2333** | **0.0511** | **0.5421** |
| quota N=20, Q=2 | 20 | 2 per contract | 0.3667 | 0.6333 | 19 | 0.0948 | 0.1667 | 0.0274 | 0.5063 |
| pooled N=40, depth 50 | 40 | pooled | 0.3667 | 0.7000 | 21 | 0.1197 | 0.2000 | 0.0721 | 0.5229 |
| pooled N=40, depth 25 | 40 | pooled | 0.3667 | 0.7000 | 21 | 0.1198 | 0.2000 | 0.0722 | 0.5229 |
| quota N=40, Q=1, depth 25 | 40 | 1 per contract | 0.3667 | **0.8667** | **26** | 0.0950 | 0.1333 | 0.0259 | 0.4935 |

**Findings.**

1. **The quota does not beat the current run.** At N=20, `recall@40` falls 0.4000 → 0.3667 and
   `span_recall@40` falls 0.2333 → 0.1667. At N=40, `recall@40` is unchanged at 0.3667 and
   `span_recall@40` falls 0.2000 → 0.1333. No arm improves on the pooled rule at the same budget.
2. **No paired difference is significant.** Exact McNemar on the same 30 items: page hits
   1 quota-only vs 1 pooled-only at N=40 (p=1.0000), span hits 0 quota-only vs 2 pooled-only
   (p=0.5000). At N=20 the page test is 1 vs 2 (p=1.0000) and the span test 0 vs 2 (p=0.5000).
3. **The quota does transmit stage-one coverage.** `identified@40` rises 21 → 26 at N=40 with Q=1,
   which equals the 26/30 stage one reaches (D37). The pooled rule converts 21 of those 26
   contracts; the quota converts all 26.
4. **One chunk per contract is too little for a span.** Of the 26 identified contracts, only 4 put
   a span-bearing chunk inside the budget (4/30 overall). At Q=2 (N=20) the count is 5/30, against
   6/30 and 7/30 for pooled. The gold span competes with the same contract's other chunks, and a
   uniform quota resolves that competition in the contract's favour, not the span's.
5. **MRR falls in every quota arm** (0.1038 → 0.0948 at N=20; 0.1198 → 0.0950 at N=40). The round
   robin interleaves contracts, so a span in a contract's best chunk is returned at a rank no
   better than the number of candidates that also contribute.
6. **Fusion depth does not explain the N=40 gap.** Pooled N=40 at depth 25 and at depth 50 give the
   same 21/30 identified, 6/30 spans and a near-identical MRR (0.1197 vs 0.1198), so the depth-25
   pair above is a fair comparison.
7. **The 40 × 50 drill exceeds a pgvector limit.** `hnsw.ef_search` stops at 1000, so 40 candidates
   at depth 50 request 2,000 rows. `candidate_dense_ranked` now raises a named error for that case
   instead of a driver error, and the N=40 arms use depth 25 (40 × 25 = 1,000).

**Decision.** Do not adopt a uniform per-contract quota. Stage-one coverage is not the missing
variable: the quota reaches it exactly and still loses span hits, because a uniform share of the
budget is not a span-aware share. A later stage-two change must either size each contract's share
from evidence (its chunk count, or whether a chunk in it scores above the others) or rank chunks by
a span-level signal inside each contract. A flat Q is rejected.

**Count note.** These runs are the first two-stage runs that carry span fields; the pre-D34 N=20
runs (`20261203T151*Z`) report the same 0.40 page recall without span columns, which reproduces the
baseline in the table.

## D39 — A per-contract floor plus a pooled fill: no gain at N=20, no fill room at N=40

**2026-12-03.** D38 showed that a uniform quota reaches stage-one contract coverage (26/30) but
spends too little on the contracts that matter. This entry tests a hybrid: guarantee one chunk per
candidate contract, then fill the remaining slots from the pooled ranking across candidates.

**Method.** `retrieve_floor_then_pool` (`packages/core/retrieve.py`) takes each candidate's top
fused chunk (`drill_candidates(..., 1)`), places them first in stage-one order, then appends the
pooled ordering from `retrieve(doc_id=candidates)` without repeating a floored chunk until k is
reached. `run_eval --candidate-floor` selects the path; it requires `--candidate-docs` and is
refused with `--rerank` or `--candidate-quota`. Arms: `chunks_clause`, k=40, hybrid, `--no-generate`,
30 items. The N=20 arm uses the default fusion depth 50; the N=40 arm uses depth 25, because
40 × 50 exceeds pgvector's `hnsw.ef_search` cap (D38).

| arm | recall@40 | identified | MRR@40 | span_recall@40 | span_MRR@40 | span_coverage@40 |
|---|---|---|---|---|---|---|
| pooled N=20 | **0.4000** | 19 | **0.1038** | **0.2333** | **0.0511** | **0.5421** |
| floor + fill N=20 | 0.3667 | 19 | 0.0948 | **0.2333** | 0.0290 | 0.5420 |
| pooled N=40, depth 25 | 0.3667 | 21 | **0.1198** | **0.2000** | **0.0722** | **0.5229** |
| floor + fill N=40, depth 25 | 0.3667 | **26** | 0.0950 | 0.1333 | 0.0259 | 0.4935 |

**Findings.**

1. **N=20: the floor changes no span.** `span_recall@40` is 7/30 in both arms, and the paired test
   finds zero discordant span items (p=1.0000). The 20 guaranteed chunks are already the pooled
   ordering's own top chunks for those contracts, so the floor adds no span the pooled rule misses.
2. **N=20: the floor costs a page and rank position.** `recall@40` falls 0.4000 → 0.3667 (one item
   that pooled finds, floor misses, exact McNemar p=1.0000), MRR falls 0.1038 → 0.0948 and span MRR
   falls 0.0511 → 0.0290. The floor displaces deeper chunks of the contracts the pooled ordering
   ranks well, and the interleave pushes the same spans later in the list.
3. **N=40: the arm is the Q=1 quota by construction.** 40 candidates × one guaranteed chunk fills
   all 40 slots, so no fill runs. The arm matches D38's quota N=40 Q=1 on every field, with zero
   discordant items (p=1.0000). Its contract count (26/30) is stage-one coverage; its span count
   (4/30) is the D38 result.
4. **The floor does reach stage-one coverage where there is room for it to matter.** At N=40 the
   guarantee raises `identified@40` 21 → 26 as in D38. At N=20 it cannot: stage one's top 20 holds
   19 gold contracts, and the pooled run already returns all 19.
5. **The rule's own regime is N between k/2 and k.** With N ≥ k the floor consumes the budget (row
   3); with N well below k the pooled ordering already covers the candidates (row 1). Only N=30 with
   k=40 (30 floored, 10 filled) tests the rule as specified, and it is not measured here.

**Decision.** Do not adopt the floor-then-fill rule. It is dominated by the pooled rule at N=20 and
is not a distinct rule at N≥k. The result also closes the D38 branch opened by stage-one coverage:
both allocation rules that guarantee a contract a chunk reach 26/30 contracts and lose spans,
because the span is not the contract's best chunk for most items. Stage two needs a span-level
signal, not a contract-level budget rule.

**Count note.** `span_coverage@40` differs between the N=20 arms by 0.0001 (0.5421 vs 0.5420): the
same seven spans are found, at slightly different ranks.

## D40 — Floor-then-fill at N=30: the only size where the rule acts as specified, still no gain

**2026-12-03.** D39 found the hybrid rule degenerate at N=40 (no fill room) and inert at N=20 (the
floor reorders the pooled result without adding a span). N=30 with k=40 is the regime the rule was
written for: 30 guaranteed chunks plus 10 filled slots.

**Method.** Pooled and floor-then-fill runs at `--candidate-docs 30`, k=40, `chunks_clause`, hybrid,
`--no-generate`, 30 items. Both arms use `--pool-depth 30`: 30 candidates × 30 rows is 900, under
pgvector's `hnsw.ef_search` cap of 1000, so the drill arm can run at the same fusion depth as the
pooled arm.

| arm | recall@40 | identified | MRR@40 | span_recall@40 | span_MRR@40 | span_coverage@40 |
|---|---|---|---|---|---|---|
| pooled N=30 | **0.3333** | 21 | **0.1193** | **0.1667** | **0.0711** | **0.5083** |
| floor + fill N=30 | **0.3333** | **25** | 0.0942 | 0.1333 | 0.0260 | 0.5029 |

**Findings.**

1. **Page recall is identical.** Both arms return 10/30 gold pages (`0.3333`); the paired test has
   one page item for each arm (exact McNemar p=1.0000).
2. **Span recall is one item worse, not better.** 5/30 pooled vs 4/30 floor, one discordant item in
   the pooled arm's favour (p=1.0000). No span appears in the floor arm that the pooled arm misses.
3. **Ranking degrades measurably.** MRR falls 0.1193 → 0.0942 and span MRR 0.0711 → 0.0260. The
   floor puts 30 guaranteed chunks ahead of the pooled order, so a correct chunk sits at returned
   rank 3 to 30 even when the pooled rule would place it first.
4. **The guarantee transmits stage-one coverage exactly at every size tested.** `identified@40` equals
   stage one's own count in each arm: 19 at N=20 (D37 19/30), 25 at N=30 (D37 25/30), 26 at N=40
   (D37 26/30). The pooled rule converts 19, 21 and 21 of those. Guaranteeing chunks does what it
   says; it is the span that does not follow.
5. **Even its own regime does not beat the current run.** Against pooled N=20 (D21), the floor N=30
   arm has page hits 3 pooled-only vs 1 floor-only (p=0.6250) and span hits 3 vs 0 (p=0.2500).

**Decision.** D39 stands: the floor-then-fill rule is not adopted. Span loss is at most one item at
any candidate count and no paired test is significant, so the honest reading is that the rule is
neutral at best on recall and worse on rank. Close the contract-level budget branch: uniform quota
(D38) and floor plus fill (D39, D40) all reach stage-one coverage and none beats the pooled rule on
spans. The next stage-two change must score chunks by a span-level signal inside each contract.

**Count note.** Pooled N=30 gives 10/30 pages and 5/30 spans, below pooled N=20 (12/30, 7/30). The
candidate count itself costs precision here, so a wider candidate set is not free even with the same
40-slot budget.

**Code status (2026-12-04).** The rejected stage-two paths were deleted once this branch closed:
`retrieve_quota` and `retrieve_floor_then_pool` left `packages/core/retrieve.py`, the
`--candidate-quota` and `--candidate-floor` flags and their paired validation left
`services/eval/run_eval.py`, and `db.chunk_texts_with_counts` (added only to carry `token_count` for
these picks) left `packages/core/db.py`. `tests/test_quota.py` is removed with its nine tests. The
run files under `docs/runs/` still record `candidate_quota` and `candidate_floor` in their metadata,
so every D38-D40 number stays reproducible by reading its file; only re-running the arms needs the
code again, from commit `9af6e4c`.

## D41 — Lexical magnitude as the span-level stage-two signal: worse overall, better given a page

**2026-12-04.** D38-D40 closed contract-level budget rules and left one hypothesis: stage two fuses
by RRF *rank*, and rank is not comparable across contracts of different length and vocabulary, while
the underlying magnitudes (cosine, `ts_rank`) are. The gold span is verbatim clause text, so a lexical
magnitude was the cheapest span-directed signal to test: one run, no new code.

**Method.** `--candidate-docs 20 --retriever lexical --ks 40 --chunk-table chunks_clause
--no-generate`, 30 items, stage one unchanged (hybrid document ranking, 19/30 identified). Stage two
ranks the candidate contracts' chunks by Postgres `ts_rank` alone across the union, with no RRF and no
dense term.

| arm | recall@40 | identified | MRR@40 | span_recall@40 | span/given-page | span_coverage@40 |
|---|---|---|---|---|---|---|
| pooled hybrid N=20 (D21) | **0.4000** | 19 | **0.1038** | **0.2333** | 0.5833 | **0.5421** |
| lexical stage two N=20 | 0.1667 | 7 | 0.0696 | 0.1333 | **0.8000** | 0.2583 |

**Findings.**

1. **Coverage collapses.** Lexical magnitudes concentrate: the 40 slots contain the gold contract for
   only 7/30 items, against 19/30 for the pooled rule over the same 19 stage-one candidates. Page
   recall falls 12/30 → 5/30,
   with seven page items in pooled's favour and none in lexical's (exact McNemar p=0.0156) — the only
   significant paired result in the whole stage-two thread, and it is a loss.
2. **Spans fall with the pages.** 7/30 → 4/30, four discordant items to pooled, one to lexical
   (p=0.3750); `span_coverage@40` halves, 0.5421 → 0.2583.
3. **Conditional on reaching the page, lexical is more span-precise.** `span_recall_given_page@40` is
   0.8000 (4/5) against pooled's 0.5833 (7/12), and `span_recall_given_doc@40` 0.5714 against 0.3684.
   So the magnitude does carry span information — the gold clause outranks the rest of its own
   contract's chunks more often than under RRF — but the score is not comparable across contracts, so
   it spends the budget on the few contracts whose `ts_rank` is highest. That is the same failure the
   D38-D40 rules hit from the opposite direction: a signal that conditions on one contract cannot
   decide *which* contract deserves the slots.

**Decision.** Not adopted. The pre-registered rule asked for spans up ≥2 with pages not below 12/30;
spans fell 3 and pages fell 7, so the run answers its question negatively on the aggregate metric.
The conditional result is the one useful piece of evidence: magnitude beats rank *inside* a contract
and loses *across* contracts, which is exactly what per-contract min-max normalisation followed by a
pooled sort would test (untested, unmeasured — no code was written for it).

**Limit.** One gold set, 30 items, so 5 pages and 4 spans give wide intervals; the p=0.0156 page test
is the only significant result and the direction, not the size, should be trusted.

## D42 — Per-contract normalised magnitudes: repairs D41's collapse, adds nothing over rank fusion

**2026-12-04.** D41 left one specific follow-up: its lexical order found the span more often than the
pooled rule *conditional on reaching the page* (0.8000 vs 0.5833) but wasted the budget on the few
contracts with the largest `ts_rank`. Normalising each signal inside its own contract should keep the
conditional advantage and restore coverage.

**Method.** `retrieve_normalised` (`packages/core/retrieve.py`, `--candidate-normalise`): drill every
stage-one candidate 50 chunks deep by dense and by lexical (`candidate_dense_ranked`,
`candidate_lexical_ranked`; 50 × 20 = 1000, the `hnsw.ef_search` ceiling), min-max normalise each
signal within the row's own contract, average the two (a missing signal is 0.0), sort the union pooled,
take k. Ties break on raw dense, then raw lexical, then chunk id. Run:
`--candidate-docs 20 --candidate-normalise --ks 40 --chunk-table chunks_clause --no-generate`.

| arm | recall@40 | identified | MRR@40 | span_recall@40 | span/given-page | span_coverage@40 |
|---|---|---|---|---|---|---|
| pooled hybrid N=20 (D21) | **0.4000** | 19 | 0.1038 | **0.2333** | 0.5833 | **0.5421** |
| per-contract normalised N=20 | 0.3667 | 19 | **0.1094** | 0.2000 | 0.5455 | 0.5310 |
| lexical magnitude N=20 (D41) | 0.1667 | 7 | 0.0696 | 0.1333 | 0.8000 | 0.2583 |

**Findings.**

1. **Coverage is repaired.** 11/30 pages and 19/30 contracts, against 5/30 and 7/30 for D41 — the
   normalisation does what it was meant to do to the budget, seven page items recovered (p=0.0703).
2. **Nothing is gained over the rank-fusion baseline.** 12/30 pages → 11/30 (one item, pooled's way,
   p=1.0000) and 7/30 spans → 6/30 (one item, pooled's way, p=1.0000). MRR is marginally higher
   (0.1094 vs 0.1038) and `span_coverage@40` marginally lower (0.5310 vs 0.5421).
3. **D41's conditional advantage does not survive.** `span_recall_given_page@40` falls from 0.8000 to
   0.5455, below pooled's 0.5833. The precision D41 saw came from the unnormalised scale concentrating
   on contracts whose own chunks then competed against almost nothing; once contracts compete on equal
   footing, the normalised magnitude carries no more span information than RRF rank does.
4. **The construction reproduces D39 at the top of the order, as expected.** Min-max makes every
   contract's best chunk 1.0, so the first 20 slots are one chunk per contract — exactly D39's floor.
   The two arms land in the same place (19 identified; D39 11/30 pages, 7/30 spans; D42 11/30,
   6/30), which is the point: only the fill ordering below rank 20 differs, and it changes nothing.

**Decision.** Not adopted. Stage two stays the pooled hybrid rule (D21). The stage-two thread is now
closed on its own terms: quota (D38), floor plus fill (D39, D40), lexical magnitude (D41) and
per-contract normalised magnitude (D42) have all been measured against the same baseline, and none
beats it on `recall@40` or `span_recall@40`. Remaining levers are outside stage-two ordering — the
gold span's contract not being identified (11/30 pages lost at stage one at N=20), and the chunking
ceiling (D34: 24/30 scoped at k=40, so six items are unreachable at this granularity even with the
right contract).

**Limit.** One gold set, 30 items; every difference here is one item and none is significant, so this
is a tie recorded as a tie, not a small loss.

**Code status (2026-12-04).** The rejected path was deleted once this branch closed:
`retrieve_normalised` and `_normalise_per_contract` left `packages/core/retrieve.py`, the
`--candidate-normalise` flag with its paired validation and the `normalise` plumbing left
`services/eval/run_eval.py`, and `db.chunk_texts_with_counts` (re-added only to carry `token_count` for
these picks) left `packages/core/db.py`. `tests/test_normalised.py` is removed with its eight tests.
The run file `docs/runs/20261204T135407Z-twostage20-normalised.json` still records
`candidate_normalise: true` in its metadata, so every D42 number stays reproducible by reading its
file; only re-running the arm needs the code again, from commit `42ae024`.

## D43 — Read-time neighbour-window expansion: pre-registered

**2026-12-04.** D42 closed stage-two ordering: every rule that trades contracts against each other
loses to the pooled hybrid ranking. The measured loss is no longer ordering, though. Only 6 of 11
page hits carry the clause (`span_recall_given_page@40` 0.5833), `span_coverage@40` is 0.5421, and
the D34 taxonomy attributes 5 misses to window seams plus 1 to a page break. D35 and D36 attacked
those seams by re-chunking and both paid in page recall or index size (rejected). This tests the
other side: leave the index and the selection alone and widen what each selected chunk is *read
as*.

**Method.** `retrieve_expanded` (`packages/core/retrieve.py`, `--candidate-neighbours R`): run the
pooled N=20 stage two exactly as the baseline (`--candidate-docs 20`, hybrid, k=40,
`chunks_clause`), then for each of the 40 selected chunks fetch the chunks within R positions of it
in the same contract's `(page, chunk_index)` reading order (one query, `db.chunk_neighbourhood`) and
return one passage per selected slot whose `text` is those chunks in reading order. Positions rather
than raw indices are required: this corpus restarts `chunk_index` on every page (D20), so a bare
index range pulls the same index from every page of the contract. The probe that found this ran
before the measurement; no number below depends on the defective query. The slot's `page`, `score` and `chunk_id` stay the
selected chunk's: expansion never adds, drops or reorders a slot (40 rows, same order).
`token_count` is the sum of the parts, so the 40-token window overlap is counted twice and the
figure is an upper bound on new text.

**Merge correction, made after the first full arm and before the second.** The first arm
(`twostage20-neighbour`, run `20261204T161920Z`) concatenated the window texts as selected. Adjacent
windows repeat their boundary text, so every seam read `[tail][tail][continuation]`: gold spans that
crossed a seam reached `span_coverage` 1.0 under token LCS but still failed `span_rank`'s verbatim
containment (g016 and g022 are the clear cases). That is a defect in the merge, not in the lever, so
the merge now removes the shared suffix/prefix at each seam (`_merge_texts`) and `token_count` is
measured on the merged text with the corpus's own bge tokenizer rather than summed from the parts.
The adopt rule below is unchanged and applies to the corrected arm (`twostage20-neighbour-merge`);
both runs are kept as evidence.

**Pre-registered adopt rule.** Measured against `20261203T190959Z-twostage20-pooled.json` (N=20,
k=40, same table, no pool override) on the same 30 items:

1. `page_recall@40` must equal 0.4000. It is equal by construction (each row keeps its selected
   chunk's page), so this is a verified no-op, not evidence of quality.
2. `span_recall@40` must rise by at least 3 items (0.2333 → ≥0.3333). The mechanism can only reach
   the chunk-boundary items (5 of 30), so 3 is the smallest rise that is not one item of noise.
3. `span_coverage@40` must rise (0.5421 → >0.5421).
4. The price must be reported and bounded: median passage tokens per item, computed from each
   run's own hit rows, must not exceed 2.5× the baseline. The 6,164-token adopted context is
   already the largest cost the project ships, so a wider read is only adoptable inside a stated
   multiple of it.

Adopt only if all four hold; otherwise record the point estimates, the paired McNemar result and
the cost, and reject. **Power, stated before the run:** with 30 paired items the smallest
one-directional difference exact McNemar can resolve at p<0.05 is 6 items, so a +3 to +5 result is
a point estimate, not a significant gain, and the decision must rest on the pre-registered
mechanism and cost rule rather than on the p-value.

**Measured result.** Runs: `docs/runs/20261204T161920Z-twostage20-neighbour.json` (raw
concatenation, the pre-correction arm) and `docs/runs/20261204T163605Z-twostage20-neighbour-merge.json`
(corrected merge). Both are 30 items, N=20, hybrid, k=40, `chunks_clause`, no pool override, no
generation, 179.7 s / wall clock for the corrected arm.

| metric | pooled N=20 | raw concatenation | corrected merge |
|---|---|---|---|
| `recall@40` (page guard) | 0.4000 (12/30) | 0.4000 (12/30) | **0.4000 (12/30)** |
| `doc_recall@40` | 0.6333 (19/30) | 0.6333 (19/30) | 0.6333 (19/30) |
| `span_recall@40` | 0.2333 (7/30) | 0.2667 (8/30) | **0.3333 (10/30)** |
| `span_recall_given_page@40` | 0.5833 | 0.6667 | **0.8333** |
| `span_mrr@40` | 0.0511 | 0.0748 | 0.0879 |
| `span_coverage@40` | 0.5421 | 0.6600 | **0.6511** |
| median passage tokens per item | 6,151 | 18,463.5 (3.00×) | **15,665.5 (2.55×)** |

**Paired against the pooled run** (exact two-sided McNemar, 30 shared `item_id`s):

| arm | page hit | span hit | gained | lost | p |
|---|---|---|---|---|---|
| raw concatenation | 12/30 → 12/30 | 7/30 → 8/30 | g011 | — | 1.0000 |
| corrected merge | 12/30 → 12/30 | 7/30 → 10/30 | g011, g016, g022 | — | 0.2500 |

The corrected merge recovers three of the six items D34 attributed to chunking (g011, g016, g022).
It does not recover g017 (the page-break item) or g023/g024, which are longer than a 160-token
window (D36). `span_coverage@40` rises on 23 items and falls on none; the two items whose coverage
reached 1.0 without a verbatim hit in the raw arm (g016, g022) become hits once the duplicated seam
text is removed, which is what identified the merge defect.

**Decision: not adopted.** The pre-registered rule fails on its fourth condition only. Conditions
1-3 hold exactly: page recall is 0.4000 (equal by construction, no discordant item), span recall
rises by 3 items, and coverage rises. Condition 4 fails: 15,665.5 median passage tokens is 2.55×
the 6,151 baseline, above the 2.5× cap of 15,377.5 by 288 tokens (1.9%). The +3 span result is also
below the 6-item floor this 30-item set needs for p<0.05 (p=0.2500), exactly as the entry stated
before the run, so it is a point estimate with a measured mechanism, not a significant gain. The
mechanism is real and concentrated where predicted -- `span_recall_given_page@40` rises from 0.5833
to 0.8333 with the page metric untouched -- but the price is the decision: 2.55× the context for
three spans. A cheaper read (one-sided neighbour, or only the seam-adjacent chunk) is unmeasured and
not adopted here.

**Code status (2026-12-04).** The rejected path was deleted once this thread closed:
`retrieve_expanded`, `_merge_texts` and `_passage_tokens` left `packages/core/retrieve.py`, the
`--candidate-neighbours` flag with its validation and the `candidate_neighbours` metadata left
`services/eval/run_eval.py`, `db.chunk_neighbourhood` left `packages/core/db.py`, and
`tests/test_expand.py` is removed with its twelve tests. Both run files under `docs/runs/` still
record `candidate_neighbours: 1`, so every D43 number stays readable; re-running the arm needs the
code again, from commit `aec3544`, which is also where the raw-concatenation arm that exposed the
merge defect is reproducible.

## D44 — Provider-independent generation: an OpenAI-compatible adapter for the k=40 answer arm
**2026-12-05, written before the arm was run.**

**Problem (D28).** No answer metric exists at the adopted K=40. Four attempts produced 0/20
answers: the Gemini free tier allows 20 requests per day and 5 per minute, and failed calls count
against the day, so one outage burns the whole allowance. D28's protocol is sound and unrun; the
restriction is the provider's quota, not the harness. A paid key would remove it and is not
available, so the answer step needs a second provider path, not another retry.

**Decision.** Add a second adapter behind the existing seam (D1): `GENERATOR=openai` builds
`packages/core/models/openai_compatible.py`, which speaks `POST {base}/chat/completions` with a
system and a user message, `temperature=0`, and optional `response_format={"type":"json_object"}`.
Ollama's `/v1` API, llama.cpp's server, LM Studio, vLLM and hosted OpenAI-compatible APIs all
accept that shape, so one stdlib-only adapter covers a local model and a paid endpoint without a
new dependency. `GENERATOR` defaults to `gemini`, so every committed answer number keeps the code
path that produced it, and the Gemini adapter is unchanged.

This is a transport change, not a second answer path. `SYSTEM`, `PROMPT_VERSION` (`v1`),
`build_prompt`, `MAX_CONTEXT_CHARS`, the JSON `{answer, citations}` contract,
`parse_model_json`, the citation filtering against the passages actually sent, and the answer
cache are shared. The cache key already contains the model name, so an OpenAI-compatible answer
can never be served to a Gemini run or vice versa.

**Protocol (pre-registered; the command is the run).**

```
GENERATOR=openai OPENAI_BASE_URL=<endpoint> OPENAI_MODEL=<served model id> \
  uv run python -m services.eval.run_eval --mode retrieval --chunk-table chunks_clause \
  --k 40 --limit 20 --tag clause40-answers-openai
```

Same 20 items, retrieval setting, unscoped hybrid, no rerank, prompt `v1`, temperature 0, JSON
mode, cache on, one generation attempt per item (`max_attempts = 1`, kept from D28 so a failure is
recorded rather than retried away). The run file already records provider and model; the endpoint
base URL is recorded in this entry when the endpoint is chosen, **before** the run, because the run
file has no field for it.

**Metrics (definitions unchanged, D14/D20/D22).** The D28 list, with the same denominators:
`answer_coverage` over all 20; `answer_span_f1` over answered; `answer_span_hit@0.5` over all 20
and over answered; `answer_citation_correct` over all 20 and over answered; `grounded` over
answered; run-level input/output tokens; median generation latency. Wilson intervals from the run
file.

**Adoption/publish rule (all required to publish a rate).** (1) The run answers all 20 items
(`answer_coverage = 1.0`); any failure is published as a provider outcome with its count, and no
answer rate is quoted without its denominator. (2) Every number carries the served model string
and `provider: openai`; none is labelled Gemini or compared to a Gemini number as if only the
provider differed. (3) D28's TODO for K=40 may be closed as *measured on the OpenAI-compatible
arm*; **Gemini at K=40 remains unmeasured** and stays `TODO` until the free tier or a paid key
allows it. (4) No cross-provider conclusion: a difference between this arm and D24's oracle run
mixes model and context, so it is not reported as an effect of either. The paired oracle
comparison D28 pre-registered is therefore out of scope for this arm unless an oracle run with the
*same* served model is also recorded; that second arm is not pre-registered here and would need
its own entry before running.

**Known limitations, recorded before the run.** (a) Two endpoints serving the same model string
would share cache entries, because the key holds `model.name` and not the base URL -- `OPENAI_MODEL`
must be the endpoint's own id. (b) `response_format` support varies; `OPENAI_JSON_MODE=0` drops the
field and the prompt still demands JSON, so a server without JSON mode fails loudly in
`parse_model_json` rather than returning prose. (c) `temperature=0` is sent, not enforced: a local
sampler may not be exactly greedy, so answers are not bit-reproducible. (d) `OPENAI_API_KEY` is
optional and sent as a bearer token when set; nothing else authenticates. (e) A local model's
answer quality is that model's, not Gemini's, which is why rule (3) keeps Gemini's K=40 number
open.

**Status at writing: the adapter is implemented and verified offline; the arm has not run.** No
endpoint answered on this machine when the entry was written (`127.0.0.1:11434` and
`127.0.0.1:1234` refused, no local serving runtime installed), so no measurement exists and none
is claimed. D28 remains blocked on Gemini quota; this entry removes the quota from the answer
step's critical path as soon as an endpoint is configured.

**Chosen endpoint (2026-12-06, recorded before the first k=40 item).** Local Ollama 0.40.21 on
this machine, `OPENAI_BASE_URL=http://127.0.0.1:11434/v1`, `OPENAI_MODEL=clauselens-qwen3b`,
`OPENAI_TIMEOUT=600`, JSON mode on, one attempt per item. `clauselens-qwen3b` is an Ollama model
created from `qwen2.5:3b-instruct` (Q4_K_M, 1.9 GB, id `357c53fb659c`) with `num_ctx 16384` and
`temperature 0`; `ollama show clauselens-qwen3b --parameters` returns both values. The context
size is load-bearing rather than cosmetic: `num_ctx` is not a field of the OpenAI-compatible
request, Ollama's server default is 4096 tokens, and 40 slots render 33,744-35,250 characters
(~9k tokens), so without the custom model the endpoint would silently truncate the passages while
the run still reported k=40. `max_tokens` is not sent, so the server's own output cap applies.
A k=4 smoke test through `python -m packages.core.generate` returned a grounded answer with
`model=clauselens-qwen3b prompt=v1` and 1022 input tokens before this line was written; it is a
plumbing check, not an arm result.

**Limitation added with the endpoint choice.** The model is 3B at Q4 on a 4 GB GPU, so latency is
much higher than a hosted model's and is recorded per item rather than assumed; and this arm's
answers are that model's, which rule (3) already separates from any Gemini number.

**Update (2026-12-06): the arm ran and the coverage condition holds.**
`docs/runs/20261206T162447Z-clause40-answers-openai.json`: 20/20 answered, `answer_span_f1`
0.2538, `answer_span_hit` 2/20, `answer_citation_correct` 4/20, `grounded` 20/20, median 8.4 s per
answer. Published under this rule's conditions, with `provider: openai` and model
`clauselens-qwen3b` on every number; Gemini at K=40 remains `TODO`. One further fact belongs to
the record: the gold set asks six distinct questions over 20 items, and unscoped retrieval makes
a repeated question render the same prompt, so 15 of the 20 rows were cache hits and the arm holds
six distinct generations, not 20. The item-row denominators are the ones D14/D20 define, so the
rates stand as defined, but the effective sample is smaller than the row count implies and no
significance is claimed. D28's paired oracle comparison is not run and remains out of scope.
