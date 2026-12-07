# Results

## Current retrieval setup

The hosted workspace searches the owner's uploaded documents, with an optional single-file
scope. Its retrieval uses SQLite full-text search. The CUAD benchmark measures a separate
hybrid retrieval path over the 50-contract corpus. The default offline CUAD path is
`chunks_clause`, hybrid, unscoped, `k=40`, with the normal 50-deep per-signal pool.

| Recorded experiment | Exact page recall | Document recall | Answer outcome |
|---|---:|---:|---|
| [Clause index, normal pool, 30 items across six clause types](runs/20261202T175117Z-sixtype-retrieval.json) | 11/30 (37%, 95% Wilson CI 22–54%) | 23/30 (77%) | Retrieval only |
| [Clause index, normal pool, 20-item D44 arm](runs/20261206T162447Z-clause40-answers-openai.json) | 6/20 (30%, 95% Wilson CI 15–52%) | 14/20 (70%, 48–85%) | 20/20 answered; 2/20 span hits; 4/20 correct page citations |
| [Clause index, fixed 60-deep pool, 30 items](runs/20261130T084706Z-clause60-fix.json) at k=40 | 16/30 (53%, 36–70%) | 22/30 (73%, 56–86%) | Retrieval only |
| [Historical oracle, gold page supplied](runs/20261129T134037Z-oracle20.json) | Gold page supplied | Gold document supplied | 13/20 answered and 13/20 cited the gold page correctly; 7 generation failures |

These small samples give wide intervals. The oracle's 13/13 conditional citation score applies
to answered items only. D44 used `clauselens-qwen3b` through an OpenAI-compatible endpoint and
completed all 20 items on that arm. A full 30-item paid generation run remains unmeasured here.

In the D44 default-depth arm, six questions missed the document altogether and eight more
found the document but missed the expected page. The workspace accepts an explicit document
scope to remove the identification step when the user knows the source. Unscoped CUAD
document-first experiments are recorded in [the run index](runs/README.md).

### Workspace checks

The [workspace integration fixtures](../tests_integration/test_documents.py) cover one-file
questions, a two-file workspace, questions with no evidence, and a question whose correct file
is outside the selected scope. These two positive and three abstention cases are regression
checks. They measure retrieved source selection and abstention with generation disabled.
Additional integration checks cover quote validation, retention, and the shared model limit.

On the same six-clause CUAD questions and gold-set hash as the 30-item scope-free baseline,
[supplying the correct contract](runs/20261202T180110Z-sixtype-scoped.json) yielded 30/30 exact
pages, and [ranking 20 candidate contracts first](runs/20261203T145723Z-sixtype-twostage20.json)
yielded 12/30. That one-item change in exact-page hits is within the uncertainty of the
sample. The hosted workspace uses the document picker to scope retrieval when the source is known.

Every number below comes from a run file committed under `docs/runs/` (the run JSON is the
record: it carries the timestamp, model, k, gold-set hash and per-item ranks). New runs are
written to `services/eval/runs/`, which is gitignored; a run is copied into `docs/runs/` when its
numbers are published here, so a fresh clone can trace every value.
Unmeasured things are written as `TODO`, never estimated. **Corpus statistics are not results**
— the chunking table in `docs/decisions.md` D9 describes the data, not retrieval quality.

## 2026-11-28 — Week-1 dense baseline

Run file: `docs/runs/20261128T192629Z-full.json` (tag `full`).

| field | value |
|---|---|
| date (UTC) | 2026-11-28T19:26:29Z |
| retriever | dense only: bge-small-en-v1.5, cosine, query instruction prefix, **no** BM25/reranking/filters (D12, D13) |
| embed model | `BAAI/bge-small-en-v1.5` (384d, L2-normalised) |
| corpus | 50 CUAD contracts, 1659 chunks, loaded 2026-11-28 |
| corpus selection hash | `08d28f3660d3da00d5f29d43c774c19b88dd3a203b9f83b1e5f55a108a334c26` |
| gold set | `datasets/gold-extractive.jsonl`, 30 items (15 governing law, 15 termination for convenience), sha256 `78995446…693f2`, built 2026-11-28T19:25:57Z |
| k | 8 |
| generation | **none** — `answer` is `null`; this run measures retrieval only |
| prompt version | n/a (no prompt exists yet) |
| cost | $0.00 — no API calls in this run |

| metric | value |
|---|---|
| recall@1 (right doc **and** page) | **0.0000** (0/30) |
| recall@3 | **0.0667** (2/30) |
| recall@8 | **0.0667** (2/30) |
| doc_recall@8 (right contract, any page) | **0.1333** (4/30) |
| MRR@8 | **0.0222** |
| items with a document hit but a page miss in the top 8 | 2 |
| median retrieval latency | 275 ms (single-threaded, includes the Neon round trip) |
| wall clock for 30 items | 30.9 s |

Subset run, same day, first 10 gold items (5 per clause): `docs/runs/20261128T192646Z-fast.json` —
recall@1/3/8 = 0.0, doc_recall@8 = 0.0, MRR@8 = 0.0. It is a *subset*, not a second
measurement: quote the 30-item numbers, not these.

### What this says, and what it does not

Out of 1659 chunks, 8 retrieved chunks per question, a page-level recall@8 of 2/30 is the
honest baseline for this naive retriever. Two cautions before anyone quotes it:

- **n = 30 is small.** One item is worth 3.3 points of recall, so treat these as a direction,
  not a precise level. A single number cannot separate "weak retriever" from "weak gold pages".
- **4 of 30 items retrieved the right *document*** but only 2 of those cited the right page,
  and 2 items had a document hit with the wrong page. That pattern is what D7 predicted: the
  derived `expected_page` is the most likely place for this metric to be wrong, so the
  doc-vs-page gap is reported rather than hidden.

Known contributor, not a get-out: retrieval scores cluster tightly (0.71–0.76 on the
hand-written smoke queries), and bge-small is being asked to rank 1659 chunks with no
reranking, no hybrid signal and no metadata filter. Step 5 candidates (reranking, BM25 fusion)
must be measured against this exact run.

### Where the 6.7 % goes: wrong agreement, or wrong page?

`recall@8` answers two questions at once, because **the gold questions name no contract**:
"What law governs this agreement?" is asked 15 times against 15 different documents. An item
can only put the right page first if it picks the right contract first, so the two failures are
nested. They are re-derived from the same committed run file — no second retrieval, no API call,
no quota — with:

```bash
uv run python -m services.eval.report docs/runs/20261128T192629Z-full.json
```

| k | contract hit@k (`doc_recall@k`) | clause page@k (`recall@k`) | given contract identified | identified |
|---|---|---|---|---|
| 1 | 0.0000 (0/30) | 0.0000 (0/30) | — | 0 |
| 3 | 0.1000 (3/30) | 0.0667 (2/30) | 0.6667 (2/3) | 3 |
| 8 | 0.1333 (4/30) | 0.0667 (2/30) | 0.5000 (2/4) | 4 |

The identity to read it with is `recall@k = doc_recall@k × clause_recall_given_contract@k`; at
k=8 that is `4/30 × 2/4 = 2/30`. **The contract half is the binding ceiling:** with these 30
questions, page recall could not have exceeded 0.1333 at k=8 however good the within-contract
ranking was. The 6.7 % is therefore mostly *failing to pick the right agreement*, not failing to
find the clause inside it.

By clause, at k=8:

| clause | contract hit@8 | clause page@8 | given contract |
|---|---|---|---|
| governing_law | 0.0667 (1/15) | 0.0667 (1/15) | 1.0000 (1/1) |
| termination_for_convenience | 0.2000 (3/15) | 0.0667 (1/15) | 0.3333 (1/3) |

Governing law is the harder half for contract identification (1 of 15) even though its clause is
found on the page whenever the contract is found: every contract has a governing-law section in
nearly identical wording, which is the measured form of the 0.71–0.76 score spread — dense
cosine barely separates the agreements from each other.

### The two page misses, audited: D7 is right, the retriever is not

Both misses returned the page immediately after the expected one, which looked like an off-by-one
in D7's derived `expected_page`. Checked 2026-11-28 against the source PDFs and the stored chunks,
with no API call: **the derivation is correct for both items**, and the two misses have different
causes.

| item | expected page | span on that page? | returned page | span on returned page? |
|---|---|---|---|---|
| `g012` | 24 | **yes**, char 2993 of 3548 (chunk `c1`) | 25 (doc rank 5) | no |
| `g026` | 31 | **yes**, char 3504 of 4210 (chunk `c1`) | 32 (doc rank 3) | no |

Method: normalise the gold span (129 chars for `g012`, 70 for `g026`), then search the text of
pages *p−1, p, p+1* in both the extracted PDF and the Postgres chunks. Only page *p* contains it,
in both sources, and the DB page numbering agrees with the PDF (page *p* text identical at the
start). The gold page is not off by one; nothing in D7 needs changing.

What the returned pages actually are:

- **`g012` — a different termination article.** Page 24 carries `§17.2` ("the agreement may be
  terminated by both parties with a notification period of …"), the annotated span. Page 25 opens
  `18 termination of agreement 18.1`, a *separate* termination article in the same contract. The
  retriever found the right contract and a plausible termination clause, but not the annotated
  one — a genuine retrieval error, not a bookkeeping one.
- **`g026` — the continuation page of the same clause.** Page 31 ends mid `§11.2(a)` ("… then
  Vyera may terminate this agreement pursuant to this section 11.2(a) prior to the second 2nd
  anniversary upon notice …"); page 32 opens `b following the occurrence of a commercial failure
  …`. This is one clause split across a page break, and the retriever chose the half with the
  operative sub-items (12 occurrences of "terminat*" against 6 on page 31).

So page-exact scoring treats two unlike things as one failure. `g026` is "found the clause, page
boundary disagreed with the annotator"; `g012` is "found the wrong clause".

Reproducible from the repo, offline and without quota:

```bash
uv run python -m services.eval.audit_pages --run docs/runs/20261128T192629Z-full.json
```

It prints, per item, where the span actually is (PDF and DB), the page-numbering check, and a
verdict for each retrieved hit from that document: `exact`, `continuation` (adjacent page whose
body resumes mid-clause), `new_section` (adjacent page opening a numbered article) or `other`.
On this run it returns `g012 new_section`, `g026 continuation`, `0 with a wrongly derived page`.

The verdict is a **layout heuristic** (it strips the document footer and the running header the
two pages share, then reads what the page opens with), which is why it stays a diagnostic and
not a metric:

| definition | value | how |
|---|---|---|
| `recall@8` — exact page (published headline) | **0.0667 (2/30)** | `page_rank`, unchanged |
| `page_or_adjacent@8` — exact or neighbouring page | **0.1333 (4/30)** | mechanical, from the run file |
| continuation-aware — exact, plus a page that resumes the same clause | **0.1000 (3/30)** | audited: 2 exact + `g026` |

**Decision (D18): a continuation page does not count in `recall@k`.** `page_or_adjacent@8` is
the ceiling and it is wrong in the direction that matters: it credits `g012` — a different
termination article on the next page — as readily as `g026`. A rule that could tell them apart
needs the page text and a heuristic validated on two items, and adopting it would replace a
checkable definition with a guess while hiding the one failure worth fixing. So `page_rank`
stays exact, `recall@8 = 0.0667` stands, and both alternatives are published beside it. A future
run would have to measure continuation-aware scoring over a sample large enough to validate the
classifier before it could become the headline.

Two limits on this table, stated rather than blurred:

- The conditional rate rests on **4 identified items**, i.e. two of them landing on the page.
  It is a direction, not a rate; do not quote 0.5 as "half the clauses are findable".
- Conditional recall is not monotone in k, and that is arithmetic, not regression: k=8 identifies
  one more contract (`g012`) whose page is missed, so the denominator grows while the numerator
  does not.

What this buys: contract identification and clause-page recall now have separate owners and
separate fixes (query/document selection vs. page derivation and reranking), and future run
files record both under `identified@k` and `clause_recall_given_contract@k`.

### What is not measured

- **Answer correctness / citation faithfulness** — answer correctness measured 2026-11-28 and
  2026-11-29, but **partially**: 12 of 30 and 13 of 20 items got an answer. Citation faithfulness
  is now measured on those answered items (2026-12-01, D32): 17/53 sentences and 0/12 answers
  under k=8, 14/20 sentences and 8/13 answers with the oracle page. See the sections below; do not
  quote any rate without its coverage. The 2026-11-29 oracle run shows the answer step was capped
  by retrieval, not by the model.
- **Oracle generation on the full 30 items** — `TODO`: 13/20 answered on 2026-11-29, and the free
  tier's 20 requests/day cannot cover 30 items in one day.
- **Answers at the adopted K=40** — measured 2026-12-06 on the OpenAI-compatible arm
  (`provider: openai`, model `clauselens-qwen3b`, D44), not on Gemini: 20/20 answered, 0.2538 span
  F1, 2/20 span hits, 4/20 citation-correct, 20/20 grounded. D28's Gemini attempts remain 0/20
  (provider 503/429, not answer quality); **Gemini at K=40 stays `TODO`**, and no number here is
  comparable to a Gemini number as if only the provider differed. See the D44 section at the end.
- Latency percentiles under concurrency: **measured 2026-11-30 at the adopted default** — see the
  D29 section at the end of this file (2.4 s p50 at four workers, pooling worth ~2.6×).
- Cost per question in currency: `TODO` — $0.00 on the free tier; token counts are recorded per
  item in every run file, and the measured limit and totals are in `docs/cost-log.md`.

## Answer correctness — 2026-11-28 (**partial run**, quota-limited)

Run file: `docs/runs/20261128T195209Z-answers.json`. This is the first run with a real
key. Read the coverage line before the rates: **18 of 30 calls failed provider-side**, so the two
correctness rates describe a 12-item sample plus 18 outages, not a clean 30-item measurement.

| field | value |
|---|---|
| date (UTC) | 2026-11-28T19:52:09Z |
| generation | `gemini-3.8-flash`, prompt `v1`, `temperature=0`, JSON `{answer, citations}` |
| gold set | 30 items, sha256 `78995446…693f2` (unchanged) |
| k | 8 |
| cost | $0.00 — free tier; **20 generate requests/day**, cap reached during this run |

| metric | value |
|---|---|
| answer_coverage | **0.4000 (12/30 answered)**; 10 × `503 UNAVAILABLE`, 8 × `429` daily quota |
| answer_containment (all 30 items) | **0.0000** (0/30; among the 12 answered: 0/12) |
| answer_citation_correct (all 30 items) | **0.0000** (0/30; among the 12 answered: 0/12) |
| grounded (among the 12 answered) | **1.0000** (12/12) |
| tokens | 42,288 in / 1,803 out (includes retried/streamed attempts) |
| generation latency | median 64.4 s among answered (range 7.3–117.6 s) |
| wall clock | 755.5 s for 30 items |

Traceability note: this run file was written before the answer-metric denominator was corrected
to cover **all** gold items, so its `metrics` block reports 0.0 over the 12 answered items. Both
denominators are quoted above (0/12 and 0/30, identical values) and the per-item flags
(`answer_contains_expected`, `cited_expected_page`, `grounded`) are in the run file, so the
numbers are re-derivable without trusting the stored summary.

### What these numbers mean, and what they cannot mean

- **`answer_containment` = 0 is a floor, not a grade.** The check is strict verbatim containment
  of a normalised ~150-character CUAD span, so a correct paraphrase scores 0 even with the
  right page given to the model. It is reproducible and cheap; it is not legal-answer quality
  (D15).
- **`answer_citation_correct` = 0 is explained by the two steps before it, not by the model.**
  Only 2 of 30 items had their gold page in the top-8 at all (`recall@8 = 0.0667`), and **both of
  those items (`g015`, `g024`) were among the 18 failed calls**. With retrieval at 6.7 %, this
  metric is capped at 0.0667 for the run and could not have exceeded 0/30 once those two failed.
  This run therefore says almost nothing about generation quality — which is why `--mode oracle`
  exists (D16), and why its numbers must be published beside these, not merged with them.
- **`grounded` = 12/12 is the one clean signal**: every answer the model produced cited real
  retrieved passages (validated ranks, not model-invented ids), and none was returned ungrounded.
  It says the grounding contract holds; it says nothing about whether the cited page supports the
  claim.
- Provider failures are **inside** the denominators of the two correctness rates (an answer that
  never arrived is not a correct answer) and are surfaced separately as `answer_coverage`. Do not
  quote the 0.0 rates without the 12/30 coverage.

### Measured free-tier limit (new, D1)

The 429 body is explicit: `generate_content_free_tier_requests, limit: 20, model:
gemini-3.8-flash, description: Generate content requests per day limit exceeded`. A 30-item
answer eval therefore cannot run in one day on the free tier. Options, in order of preference:
run the 10-item subset (`--limit 10 --tag answers-fast`) which fits in 20/day, enable billing, or
split the 30 items across days and say so in the run file.

## 2026-11-29 — Generation-only (oracle context): the answer step works, retrieval is the cap

`--mode oracle` bypasses retrieval and hands the model every chunk on the gold page, through the
same prompt `v1` and model. It isolates the answer step from retrieval, and the 2026-11-28 answer
run needed it: its `answer_citation_correct = 0` could not distinguish a bad model from a bad
retriever.

Run file: `docs/runs/20261129T133715Z-oracle20.json` (mode `oracle`, 20 gold items, no retrieval).
**Read the coverage line first**: 13 of 20 items got an answer. The other 7 are provider failures
— 2 × `503 UNAVAILABLE` and then 5 × `429` daily quota — not model behaviour, and they sit inside
the `0/20` denominators below.

| metric | all 20 items | among the 13 answered |
|---|---|---|
| answer_coverage | **0.6500 (13/20)** [0.4329, 0.8188] | — |
| answer_span_f1 (mean) | — | **0.7049** |
| citation_sentence_support (D32) | — | **0.7000 (14/20)** |
| citation_answer_support, every sentence (D32) | — | **0.6154 (8/13)** |
| answer_span_hit@0.5 | 0.5000 (10/20) [0.2993, 0.7007] | **0.7692 (10/13)** [0.4974, 0.9182] |
| answer_containment (verbatim, LEGACY) | 0.1000 (2/20) [0.0279, 0.3010] | 0.1538 (2/13) [0.0433, 0.4224] |
| answer_citation_correct | 0.6500 (13/20) [0.4329, 0.8188] | 1.0000 (13/13) |
| grounded | — | 1.0000 (13/13) |

Tokens and latency, from the same answers (`docs/runs/20261129T134037Z-oracle20.json`, a cache
replay that added run-level totals and reproduced all 13 answers in 14.9 s with no provider call):
**14,015 input / 1,083 output tokens** over 13 answers (≈ 1,078 / 83 per answer), generation
latency median **183.3 s**, wall 999.5 s for the live 20-item attempt.

### Paired against the same items under retrieval

`uv run python -m services.eval.compare_answers docs/runs/20261128T195209Z-answers.json docs/runs/20261129T133715Z-oracle20.json`
— same model, same prompt, only the context differs; the pair set is the **6** items both runs
answered (the intersection, not the gold set):

| metric | retrieved top-8 context | gold page given | diff |
|---|---|---|---|
| mean answer_span_f1 | 0.1684 | **0.6789** | +0.5105, bootstrap 95 % [+0.3572, +0.6701] |
| answer_span_hit@0.5 | 0/6 [0.0000, 0.3903] | **4/6** [0.3000, 0.9032] | McNemar b=0 c=4, p=0.1336 |

**Generation is not the bottleneck; retrieval is.** With the right page, the same model answers with
the clause's own wording (F1 0.70) and cites the given page every time (by construction — it was
handed that page, so `answer_citation_correct` here measures "cited what it was given", not
finding). With retrieved context on the same six items it never cited the right page and scored
F1 0.17. The 2026-11-28 `0/12` was therefore mostly a retrieval artefact, as suspected then, and
the product number stays capped by `recall@k` rather than by prompting.

The verbatim check under-credits these answers by roughly 5×: 2 of 13 pass `answer_containment`,
10 of 13 pass the graded 0.5 threshold. That is D22's argument measured on the same answers
rather than argued — a correct paraphrase is still a wrong answer to a containment test.

**What this does not say.**

- The paired set is 6 items, so McNemar cannot reach significance there (b=0, c=4, p=0.13); the
  direction is unanimous on the discordant pairs and the F1 bootstrap interval excludes zero, but
  this is a direction with a wide interval, not a precise effect size.
- 13 answered items, not 20, and the first 20 gold items rather than a random sample. A 30-item
  oracle run does not fit the free tier's 20 requests/day; it needs billing or two days.
- F1 against a CUAD span rewards quoting the operative wording. It does not check that the answer
  is right about the contract in a legal sense, and nothing here was reviewed by a human.
- Answer latency was 183 s median on this provider/day — worse than the 2026-11-28 median of 64 s
  for the same model, and a reason to treat any single wall-clock figure as provider weather.

Harness note: the live attempt was interrupted once by a dropped Postgres connection
(`SSL connection has been closed unexpectedly`) at item 9, which killed the run before any file
was written. `evaluate()` now reconnects once per item and records `db.reconnects` in the run file
(this run: 1) instead of losing the whole run; the cache kept the answers already paid for.

## Answer correctness — method

`uv run python -m services.eval.run_eval --tag answers` generates an answer for every gold item
and records, per item, the answer text, cited ranks, input/output tokens and the two checks
above. Metrics are computed over **all** gold items (`answer_coverage` exposes how many actually
got an answer), so a provider outage can only lower a rate, never shrink its denominator.

## Gold set construction (2026-11-28)

Built by `uv run python -m datasets.build_gold`, from CUAD's span annotations
(`CUAD_v1/CUAD_v1.json`), not the short answers in `master_clauses.csv` — "Delaware" and "Yes"
cannot be located on a page.

| field | value |
|---|---|
| documents with annotations | 50 / 50 |
| candidate spans located | 66 (48 governing law, 18 termination for convenience) |
| spans unlocated | **0** (no ambiguous or unmatched prefixes) |
| frozen items | 30 (15 + 15), round-robin in document order |
| page locator | normalised prefix of the CUAD span, longest match that hits exactly one page (D7) |

The 30 items are frozen and hashed. `services/eval/run_eval.py` refuses to run if the file no
longer matches `datasets/manifest.json`, so a "tuned" gold set cannot be measured by accident
(D8). Rebuilding is one command (`make gold`) and invalidates every number above.

## Metric definitions (copied from `services/eval/metrics.py`, fixed before the first run)

- **page_rank** — 1-based rank of the first retrieved chunk whose `doc_id` and `page` both equal
  the gold item's; `None` when no such chunk is in the returned list.
- **recall@k** — share of gold items whose `page_rank` is `<= k` (an item is either in the top k
  or not).
- **MRR@k** — mean of `1/page_rank` over all items, counting items not found in the top k as 0.
- **doc_recall@k** — share of gold items with a chunk from the right document anywhere in the
  top k, ignoring page — retrieved but cited the wrong page. Read it as the **contract-hit
  rate**: the gold questions name no contract.
- **identified@k** — number of gold items whose contract appears anywhere in the top k; the
  denominator of the metric below.
- **clause_recall_given_contract@k** — among the gold items whose contract was identified in the
  top k, the share whose expected page was also in it. Added 2026-11-28, **after** the first
  measured run: it changes no existing definition and no published value (every earlier number
  is re-derivable from the same run file), and it exists so "wrong agreement" and "right
  agreement, wrong page" are never reported as one number again.
- **page_or_adjacent@k** — share of gold items with a top-k chunk from the right document on the
  expected page **or on an adjacent page**. Mechanical ceiling, published beside `recall@k` and
  never in place of it: without the page text it cannot tell a clause continuing over a page
  break from a different article next door (D18).
- **stage1_doc_recall** — two-stage runs only (D21): share of gold items whose contract survived
  stage one. It is the ceiling on every chunk-level number in that run.
- **drill_page_recall@Nxc** — per-contract drill-down (D23): share of gold items whose expected page
  is in a pool of the `c` best passages from each of the `N` contracts stage one identified, laid
  out round-robin. The budget is `N × c` **slots**, not items, and duplicate pages are not
  deduplicated. `drill_page_rank@Nxc` is the 1-based slot of the first correct page.
- **drill_contract_recall@N** — the ceiling on `drill_page_recall`: share of gold items whose
  contract survived stage one. `drill_clause_recall_given_contract@Nxc` is the page rate among those;
  the three are related by `drill_page_recall = contract_recall × clause_recall`.
- **unscoped_page_recall@B** — the equal-budget baseline for a drill pool: share of the same items
  whose expected page is in the first `B` hits of one unscoped query (the `recall@B` family). A
  drill number is only a result next to this at the same `B`.
- **answer_span_f1** — mean Rouge-L F1 (longest-common-subsequence overlap over normalised
  tokens) between the generated answer and the CUAD gold span, over **answered** items. Graded
  replacement for verbatim containment: verbatim scores 1.0, no shared wording ~0 (D22).
- **answer_span_hit** — share of gold items whose answer reaches `answer_span_f1 >= 0.5` (the
  threshold was fixed before measuring); `answer_span_hit_answered` is the same over answered
  items only. Lexical, so it cannot detect a negation; not legal correctness.
- **answer_containment** — *legacy* strict floor: the answer repeats the normalised gold span
  verbatim. Kept for continuity with the 2026-11-28 run; superseded by `answer_span_f1`.
- **citation_sentence_support_rate** — among sentences in answered items, the share for which at
  least one cited passage scores >= 0.5 on the `BAAI/bge-reranker-base` cross-encoder (query =
  sentence, document = cited passage). A support proxy, not NLI entailment; answered items only
  (D32).
- **citation_answer_support_rate** — answered items whose every sentence is supported / answered
  items (D32).
- **citation_pair_support_rate** — (sentence, cited passage) pairs at or above 0.5 / all pairs;
  secondary diagnostic of citation precision (D32).

## 2026-11-29 — Hybrid retrieval: dense + Postgres full-text

Run files: `services/eval/runs/20261129T045955Z-lexical.json` (lexical only) and
`services/eval/runs/20261129T050212Z-hybrid.json` (hybrid). Measured with `--no-generate`
against the committed dense baseline (`docs/runs/20261128T192629Z-full.json`), same 30 gold
items, same k=8. No API calls, no quota spent.

Retriever: dense (bge-small cosine, query instruction prefix) fused with Postgres full-text
(`to_tsvector('english', text)` / `plainto_tsquery`, GIN index) by reciprocal rank fusion
(RRF, k=60, 50 candidates per signal). The lexical signal targets the contract-identification
ceiling (D17): governing-law clauses are near-identical across 50 agreements, so dense cosine
barely separates them, while the contract name and "governing law" wording are lexical facts.

| k | dense contract hit | dense clause page | hybrid contract hit | hybrid clause page | hybrid given contract |
|---|---|---|---|---|---|
| 1 | 0/30 (0.0000) | 0/30 (0.0000) | 2/30 (0.0667) | 1/30 (0.0333) | 0.5000 |
| 3 | 3/30 (0.1000) | 2/30 (0.0667) | 3/30 (0.1000) | 1/30 (0.0333) | 0.3333 |
| 8 | 4/30 (0.1333) | 2/30 (0.0667) | 8/30 (0.2667) | 6/30 (0.2000) | 0.7500 |

Lexical-only run, for the ablation: contract hit@8 6/30 (0.2000), clause page@8 4/30 (0.1333),
given contract 0.6667. So lexical alone already beats dense on contract identification, and the
fusion is better than either signal alone at k=8.

MRR@8: dense 0.0222, hybrid 0.0656. `page_or_adjacent@8`: dense 0.1333, hybrid 0.2333.

By clause, hybrid at k=8:

| clause | contract hit@8 | clause page@8 | given contract |
|---|---|---|---|
| governing_law | 5/15 (0.3333) | 4/15 (0.2667) | 0.8000 |
| termination_for_convenience | 3/15 (0.2000) | 2/15 (0.1333) | 0.6667 |

Contract identification roughly doubles for governing law (1/15 → 5/15). For termination it is
flat at the contract level (3/15 → 3/15), with the gain there coming on page recall (1/15 → 2/15).
Page misses in the hybrid run: `g003` (governing law, expected
p11, returned p9, doc rank 1) and `g026` (termination, expected p31, returned p32, doc rank 7) —
the latter is the known continuation page from D18, unchanged.

**The k=1 / k=3 caveat (the regression).** Clause-page recall at k=3 *drops* from 2/30 to 1/30
and the conditional rate from 0.6667 to 0.3333, even though contract hit@3 is unchanged (3/30).
At k=1 and k=8 clause-page recall rises (0/30 → 1/30 and 2/30 → 6/30). So the fusion reorders
within a contract at small k: it finds more contracts but is less likely to put the right page
first among the first three. This is one item on n=30 (3.3 points) and does not affect the default
operating point of k=8, but it is a real signal that within-contract ranking precision degraded
at small k.

**Decision (D19): adopt hybrid as the default retriever.** Rationale: the product's default k is 8,
and hybrid strictly dominates dense there on contract identification (4 → 8), clause-page recall
(2 → 6), MRR (0.0222 → 0.0656) and the conditional rate (0.5 → 0.75). k=1 also improves on both
metrics. The k=3 page dip is a single item at a non-default k and does not outweigh a 3x page-recall
gain at the operating point; it is recorded here rather than hidden. Dense stays available as an
ablation via `--retriever dense` / `retrieve(..., retriever="dense")`, and the Week-1 dense run
remains the comparison baseline. `retrieve()` and `run_eval` now default to `hybrid`.

## Reproducing

```bash
uv run python -m datasets.build_gold                    # freeze the 30-item gold set (hashes it)
uv run python -m services.eval.run_eval --tag full      # 30 items, k=8, writes a run file
uv run python -m services.eval.run_eval --limit 10 --tag fast
uv run python -m services.eval.report docs/runs/20261128T192629Z-full.json   # split, from the file
uv run python -m services.eval.audit_pages --run docs/runs/20261128T192629Z-full.json  # span vs page
```

`make` is not installed on the Windows host that produced these numbers; `make gold` and
`make eval` are one-line wrappers around the `uv run python -m ...` commands above.

## 2026-11-29 — Scoped mode and name-contract ablation (retrieval only)

Run files (all `--no-generate`, 30 gold items, k=8, hybrid retriever, sha256 `78995446…693f2`):

- `docs/runs/20261129T101248Z-unscoped-hybrid.json` — unscoped (default; whole corpus).
- `docs/runs/20261129T101623Z-scoped-hybrid.json` — `--scope scoped` (retrieval restricted to the gold contract).
- `docs/runs/20261129T101943Z-namecontract-hybrid.json` — `--name-contract` (question rewritten to name the contract).

The scoped run isolates the within-contract ranking step from contract identification: with the
contract fixed, hybrid reaches 0.9667 clause-page recall@8 (CI [0.8333, 0.9941]) and 0.7361 MRR.
The unscoped run is the product number (0.2000, CI [0.0950, 0.3731]). The gap between them is
the contract-identification ceiling, consistent with D17. Naming the contract in the question
raises doc_recall@8 from 0.2667 to 0.7667 (CI [0.5907, 0.8821]) but clause-page recall only
to 0.3000 (CI [0.1666, 0.4788]): even when the contract is identified, within-contract page
ranking stays weak, and `page_miss_but_doc_hit` rises to 14.

| mode | recall@8 | 95% CI | doc_recall@8 | MRR@8 | identified@8 |
|---|---|---|---|---|---|
| unscoped (product) | 0.2000 | [0.0950, 0.3731] | 0.2667 | 0.0656 | 8 |
| scoped (within contract) | 0.9667 | [0.8333, 0.9941] | 1.0000 | 0.7361 | 30 |
| name-contract (ablation) | 0.3000 | [0.1666, 0.4788] | 0.7667 | 0.1667 | 23 |

Wilson 95% intervals for every binomial rate are stored in each run file under `wilson_intervals`;
`services/eval/compare_runs.py` and `services/eval/report.py` print them. Model metadata (mode,
retriever, scope, name_contract, embed_model, generation, k, ran_at_utc) is recorded on every
run file.

## 2026-11-29 — Contract-identification stage: identification improved, **page recall did not**

Prompted by the D17 finding that contract identification is the binding ceiling, a two-stage
retriever was built (D21): stage one ranks **contracts** (mean cosine of each contract's best 5
chunks, fused by RRF with `ts_rank` over the whole document text), stage two ranks chunks only
inside the top N contracts. Runs (all `--no-generate`, 30 gold items, hybrid, no quota):

| run file | configuration | stage-one recall | contract hit | clause page | MRR |
|---|---|---|---|---|---|
| `20261129T101248Z-unscoped-hybrid.json` | unscoped, k=8 (baseline) | — | 8/30 (0.2667) | **6/30 (0.2000)** | 0.0656 |
| `20261129T121239Z-twostage20-final.json` | two-stage, N=20, k=8 | **16/30 (0.5333)** | 9/30 (0.3000) | **6/30 (0.2000)** | 0.0473 |
| `20261129T115722Z-unscoped-k20.json` | unscoped, k=20 | — | 13/30 (0.4333) | 8/30 (0.2667) | 0.0717 |
| `20261129T120221Z-twostage20-k20.json` | two-stage, N=20, k=20 | 16/30 (0.5333) | 12/30 (0.4000) | 6/30 (0.2000) | 0.0473 |
| `20261129T120710Z-twostage50-k8.json` | two-stage, N=50 (plumbing check), k=8 | 30/30 (1.0) | 8/30 (0.2667) | 6/30 (0.2000) | 0.0656 |

Stage one does what it was built to do: it finds the right contract for **16/30** items where the
top-8 chunk list finds it for 8/30, and `N=50` reproduces the baseline run exactly, so the filter
is faithful rather than accidentally destructive. **But page recall is unchanged at k=8
(6/30 vs 6/30, McNemar b=1 c=1, p=0.4795) and lower at k=20 (8/30 vs 6/30, b=3 c=1, p=0.6171).**

Why: page recall@k asks whether one chunk outranks every chunk from every other candidate. Filtering
to 20 contracts does not give each contract a share of the k slots — the list still fills with the
highest-scoring chunks, several of them from the same contract. Eight citation slots can address at
most eight contracts, so identification better than 8/30 cannot show up in page recall@8 by
construction. MRR falls (0.0656 → 0.0473) because the filter keeps a contract's weaker chunks that
had previously been crowded out.

**Decision (D21): not adopted as the default.** It costs an extra round trip and does not move the
product number. It stays available as `--candidate-docs N` / `retrieve(..., candidate_docs=N)`,
because `stage1_doc_recall` is a genuinely better "was the contract found?" signal than
`doc_recall@8`, and every run using it now records that ceiling.

## 2026-11-29 — Graded answer metric (re-graded, no new model calls)

Verbatim containment was replaced as the headline by `answer_span_f1` (ROUGE-L F1 against the
normalised gold span) with a binary `answer_span_hit` at 0.5 (D22). The existing committed answer
run was re-graded with `services/eval/regrade_answers.py`, which reads the stored answers and the
frozen gold — **no model call, no quota spent**:

Run file: `docs/runs/20261128T195209Z-answers.json` (`gemini-3.8-flash`, prompt `v1`, **partial:
12 of 30 answered** — read the coverage before the rates).

| metric | value | note |
|---|---|---|
| answer_coverage | 0.4000 (12/30) | quota-limited run, unchanged |
| answer_span_f1 (mean over answered) | **0.1834** | graded; the old binary reported 0 |
| citation_sentence_support (D32) | **17/53 = 0.3208** | 17 sentences have a cited passage at >= 0.5 |
| citation_answer_support, every sentence (D32) | **0/12 = 0.0000** | none of the 12 answers is fully supported |
| citation_pair_support (D32) | **17/326 = 0.0521** | most cited passages are not responsive to the sentence |
| answer_span_hit@0.5 (all items) | 0/30, CI [0.0000, 0.1135] | no answer reached the threshold |
| answer_span_hit@0.5 (answered) | 0/12, CI [0.0000, 0.2425] | same, over the 12 that exist |
| answer_containment (legacy verbatim) | 0/30 | kept for continuity with the 2026-11-28 section |

The graded metric recovers the partial overlap the binary threw away (mean 0.1834, per item 0.07–
0.30) without manufacturing a hit: those 12 answers were generated from mostly wrong contracts
(retrieval recall@8 was 0.0667 at the time), so none paraphrases the gold span closely enough to
clear 0.5. Answer quality therefore remains **unmeasured at 30 items**; a full run still needs
quota, and `--mode oracle` remains the number that isolates generation (D16).

Re-derive with:

```bash
uv run python -m services.eval.regrade_answers docs/runs/20261128T195209Z-answers.json
```

## 2026-12-01 — Citation faithfulness (re-graded, no new model calls)

`grounded` only validates citation ranks, and `answer_citation_correct` only asks whether the
cited page is the gold page; neither asks whether the cited passage supports the sentence. D32
defines a support check and re-grades the two existing answer runs **offline** — no generation,
no retrieval, no quota — with `services/eval/regrade_citations.py`:

Run file: `docs/runs/20261201T161929Z-citation-faithfulness.json` (derived; the source runs are
unchanged). The verifier is the cached `BAAI/bge-reranker-base` cross-encoder: query = answer
sentence, document = cited passage (truncated at 512 tokens), threshold 0.5. It is a **support
proxy**, not NLI entailment: a topically related passage can score high even when the sentence
overstates or negates it.

| run | answered | answer_span_f1 | sentence support | answer support (every sentence) | pair support |
|---|---|---|---|---|---|
| 2026-11-28, k=8 | 12/30 | 0.1834 | **17/53 = 0.3208** | **0/12 = 0.0000** | 17/326 = 0.0521 |
| 2026-11-29, oracle page | 13/20 | **0.7049** | **14/20 = 0.7000** | **8/13 = 0.6154** | 14/21 = 0.6667 |

Read the coverage before the rates: both runs are provider-limited. The k=8 answers are mostly
refusals or negative claims ("the passages do not state ..."), and a support scorer cannot
support an absence claim from one passage; that is why 0 of 12 answers is fully supported even
though 17 sentences are. With the gold page given, 70% of sentences and 8 of 13 answers are fully
supported, so the answer step is better than the retrieval-mode number suggests — but 5 of 13
oracle answers still contain at least one unsupported sentence (`g012`'s "do not specify" and
several two-sentence answers). `answer_span_f1` and support share the answered denominator;
neither is legal correctness. The two clause k=40 answer runs answered 0 items, so their
faithfulness rate is undefined (0/0), not zero.

Re-derive with:

```bash
uv run python -m services.eval.regrade_citations \
  docs/runs/20261128T195209Z-answers.json docs/runs/20261129T133715Z-oracle20.json
```

## 2026-11-29 — Per-contract drill-down at a stated slot budget: no gain over equal-budget unscoped

The metric was defined in D23 **before** this run (page recall in a pool of `c` passages from each
of `N` identified contracts, round-robin in stage-one order, budget `B = N × c`), together with a
pre-registered adoption rule: adopt only if the drill beats equal-budget unscoped retrieval with
McNemar `p < 0.05`, a bootstrap CI excluding 0, and at least +3/30 items at c=1 or c=2. Run file:
`docs/runs/20261129T123434Z-drill20x3.json` (30 gold items, hybrid, `N=20`, `c=1..3`, no generation,
no quota, Wilson 95% intervals).

| slot budget | drill pool | equal-budget unscoped | diff | bootstrap 95% | McNemar |
|---|---|---|---|---|---|
| 20 (c=1) | 7/30 (0.2333) [0.118, 0.409] | 10/30 (0.3333) [0.192, 0.512] | −0.1000 | [−0.2667, +0.0667] | b=2 c=5, p=0.4497 |
| 40 (c=2) | 10/30 (0.3333) [0.192, 0.512] | 11/30 (0.3667) [0.219, 0.545] | −0.0333 | [−0.2000, +0.1333] | b=3 c=4, p=1.0000 |
| 60 (c=3) | 15/30 (0.5000) [0.332, 0.668] | 16/30 (0.5333) [0.361, 0.698] | −0.0333 | [−0.2667, +0.1667] | b=5 c=6, p=1.0000 |

Ceiling and decomposition (same run): `drill_contract_recall@20` = **16/30 (0.5333)** [0.361, 0.698];
`drill_clause_recall_given_contract@20x{1,2,3}` = 0.4375 / 0.625 / **0.9375**; the identity
`drill_page_recall = contract_recall × clause_recall` holds to rounding (max delta 3.1e−5). Slots
used were exactly 20 / 40 / 60; distinct pages 20.0 / 37.5 / 54.5, so ~9% of the 60-slot pool is
duplicate pages, which the definition does not deduplicate.

**The pre-registered rule fails at every budget: drill-down is not adopted**, and single-query
retrieval stays the product path. The interesting part is *why*, and it is not a tuning failure:

- **Given the right contract, the drill works well** — 15 of the 16 identified pages are in the
  60-slot pool (0.9375), and page recall rises 7 → 10 → 15 as c goes 1 → 2 → 3.
- **The pool is capped at stage one.** 16/30 identified contracts is a hard ceiling, by construction.
- **Unscoped retrieval at the same budget is not capped by anything.** One query truncated to 60
  hits finds 16/30 pages without identifying a single contract, and the two strategies disagree in
  both directions (unscoped wins 6 items, drill wins 5, net −1).

So at large budgets the bottleneck is not how slots are allocated — it is that stage one identifies
only 16/30 contracts, while a deep unscoped query is already past that ceiling. This confirms D21's
conclusion from the opposite direction, and it is the more decisive measurement: the drill-down was
the strongest form of the identification-first hypothesis and it does not beat the baseline.

**What this run does say about the product.** The equal-budget arm is a within-run curve for plain
unscoped hybrid retrieval: 6/30 at k=8 (D19 run), 10/30 at 20 slots, 11/30 at 40, 16/30 at 60. If
context budget is the lever available today, spending it on more retrieved passages lifts page
recall 2.7× between k=8 and k=60 — a cheaper hypothesis to test next than another identification
stage, and one this run already half-measures.

**Methodological caveats, stated plainly.**
1. `unscoped_page_recall@20` here is **10/30**; the standalone k=20 run recorded 8/30. The baseline
   arm is the top-B prefix of a `B_max=60` RRF fusion, and RRF over a deeper pool ranks differently
   from a 20-deep request. Both numbers are real, they are not interchangeable, and the drill
   comparison is internally consistent because both arms come from the same fusion depth.
2. The metric is defined on one `retrieve(doc_id=<contract>)` call per candidate (`N+3` queries);
   the run produces the identical rows with two window queries (5 queries total) and verified this
   chunk-for-chunk on 40/40 contracts. Query cost is therefore 5, not 23 — recorded rather than
   quietly used to justify a different adoption rule.
3. Page-level only. A pool can contain the right page and still answer the question wrongly;
   nothing here measures generation, and no answer metric was produced.

## 2026-11-30 — Cross-encoder reranker over the hybrid pool: no gain at k=8, no loss at k=20, not adopted

Run file: `docs/runs/20261130T080622Z-rerank20.json`. The metric, the paired comparison and the
adoption rule were written in **D25 before the reranker was downloaded or run**. 30 gold items,
unscoped hybrid retrieval, 50-candidate pool, `BAAI/bge-reranker-base` cross-encoder on CPU
(`max_length 512`, batch 16, torch 2.15.0), no generation, no quota, wall 710.0 s.

One retrieval per item, two orderings — so the arms differ in nothing but order:

- **rerank** — the pool reordered by the cross-encoder, truncated at k (`page_rank`);
- **baseline** — the same rows in their original RRF order, truncated at k
  (`baseline_page_rank`).

| k | rerank clause page | baseline clause page | diff | bootstrap 95% | McNemar |
|---|---|---|---|---|---|
| 1 | 1/30 (0.0333) [0.006, 0.167] | 1/30 (0.0333) [0.006, 0.167] | 0.0000 | — | — |
| 3 | 1/30 (0.0333) [0.006, 0.167] | 1/30 (0.0333) [0.006, 0.167] | 0.0000 | — | — |
| **8** | **3/30 (0.1000)** [0.035, 0.256] | **6/30 (0.2000)** [0.095, 0.373] | −0.1000 | [−0.2667, +0.0667] | b=2 c=5, p=0.4497 |
| **20** | **8/30 (0.2667)** [0.142, 0.445] | **8/30 (0.2667)** [0.142, 0.445] | 0.0000 | [−0.1333, +0.1667] | b=3 c=3, p=0.6831 |

| k | rerank contract hit | baseline contract hit | diff | bootstrap 95% | McNemar |
|---|---|---|---|---|---|
| 8 | 4/30 (0.1333) [0.053, 0.297] | 8/30 (0.2667) [0.142, 0.445] | −0.1333 | [−0.3333, +0.0667] | b=3 c=7, p=0.3428 |
| 20 | 11/30 (0.3667) [0.219, 0.545] | 13/30 (0.4333) [0.274, 0.608] | −0.0667 | [−0.2333, +0.1333] | b=3 c=5, p=0.7237 |

MRR@20: rerank **0.0572**, baseline **0.0717**. Pool ceiling `pool_page_recall@50` = **8/30
(0.2667)** [0.142, 0.445]. Median rerank cost **18,546.8 ms per query**.

**Decision (D25): not adopted.** The pre-registered rule required, at k=8, McNemar `p < 0.05`, a
bootstrap CI excluding 0, at least +2/30 items, and median rerank ≤ 1,500 ms. The measured change
is −3 items with p=0.4497, so conditions 1–3 fail, and 18.5 s per query fails condition 4 by ~12×.
Hybrid stays the default; the reranker remains behind `--rerank`.

### What the failure measures

- **The binding constraint is pool membership, not order.** At k=20 the reranker puts all **8** of
  the reachable pages into the top 20 — it reaches the ceiling exactly. The other 22 gold pages were
  never among the 50 candidates, so no reordering could retrieve them. This is the same 8/30 that
  D23 measured at 20 slots, arrived at independently.
- **At k=8 the cross-encoder changes *which contract* wins, not how well it ranks within one.** RRF
  already had 6 of the 8 reachable pages in the top 8; reranking keeps 3. It loses five of those
  six pages — four of them governing law: `g005` 1 → none, `g027` 4 → none, `g015` 5 → none,
  `g025` 8 → 14, and `g024` 7 → 9 — while gaining `g007` (9 → 6) and `g029` (43 → 7). Contract
  hits fall from 8/30 to 4/30, including `g003`, whose gold contract RRF had ranked 1st. Fifty
  near-identical governing-law clauses are not separated better by a cross-encoder than by the
  fusion — they are separated *differently*.
- **The cost alone disqualifies it in this configuration.** 18.5 s per query against ~0.3 s for
  hybrid retrieval is a ~60× latency increase for no measured accuracy gain.

### Caveats, stated rather than implied

- One reranker, one configuration, one CPU. Pool depth, `max_length`, batch size and score
  normalisation were never tuned; the only variable examined is k.
- Page-level retrieval only. No answer was generated, so this says nothing about answer quality
  under a reranked context (that needs quota and its own pre-registration).
- n=30: a 3-item difference is ~10 points and the intervals overlap. The honest reading is "no
  measured improvement", not "the reranker is proven harmful".
- Base-run consistency check: the baseline arm reproduces the committed hybrid numbers exactly —
  6/30 pages and 8/30 contracts at k=8, 8/30 pages and 13/30 contracts at k=20 — so the comparison
  is against the published baseline, not a re-tuned one.

Reproduce (no API key, no quota; ~12 min CPU):

```bash
uv run python -m services.eval.run_eval --rerank --k 20 --no-generate --tag rerank20
uv run python -m services.eval.compare_runs --arm-baseline docs/runs/20261130T080622Z-rerank20.json --k 8
uv run python -m services.eval.compare_runs --arm-baseline docs/runs/20261130T080622Z-rerank20.json --k 20
```

## 2026-11-30 — Retrieval-depth dose-response, 20–60 slots: more context works, the budget does not stretch to it

Run file: `docs/runs/20261130T081536Z-depth60.json`. Metric, cut points, comparisons and the
adoption rule were fixed in **D26 before the run**. 30 gold items, unscoped hybrid retrieval with the
per-signal candidate pool **held at 60** so every cut point is a prefix of one fused ordering, no
generation, no quota, wall 87.0 s. This removes the fusion-depth inconsistency D23 had to caveat.

| K | clause page | Wilson 95% | contract hit | median context tokens |
|---|---|---|---|---|
| 8 | 5/30 (0.1667) | [0.073, 0.336] | 7/30 (0.2333) | 3,657 |
| 20 | **10/30 (0.3333)** | [0.192, 0.512] | 16/30 (0.5333) | 8,852 |
| 30 | 10/30 (0.3333) | [0.192, 0.512] | 16/30 (0.5333) | 13,084 |
| 40 | 11/30 (0.3667) | [0.219, 0.545] | 17/30 (0.5667) | 17,153 |
| 50 | 13/30 (0.4333) | [0.274, 0.608] | 19/30 (0.6333) | 21,239 |
| 60 | **16/30 (0.5333)** | [0.361, 0.698] | 22/30 (0.7333) | 25,572 |

`pool_page_recall@60` = 16/30 (0.5333) [0.361, 0.698]: the curve ends at its own ceiling and
independently reproduces D23's 16/30 at 60 slots. MRR@60 0.0762. Marginal yield per band: 8→20 **+5**,
20→30 **0**, 30→40 **+1**, 40→50 **+2**, 50→60 **+3**. Context cost is ~426 tokens per slot, so
60 slots is **6.99×** the k=8 context.

### Paired against the published baselines (same 30 items)

| comparison | depth arm | published | diff | bootstrap 95% | McNemar |
|---|---|---|---|---|---|
| K=20 vs published k=20 | 10/30 | 8/30 | +0.0667 | [+0.0000, +0.1667] | b=2 c=0, p=0.4795 |
| K=60 vs published k=20 | 16/30 | 8/30 | +0.2667 | [+0.1333, +0.4333] | b=8 c=0, p=0.0133 |
| depth K=50 vs published k=8 | 13/30 | 6/30 | +0.2333 | [+0.1000, +0.4000] | b=7 c=0, p=0.0233 |
| depth K=60 vs published k=8 | 16/30 | 6/30 | +0.3333 | [+0.1667, +0.5000] | b=10 c=0, p=0.0044 |
| depth k=8 vs published k=8 | 5/30 | 6/30 | −0.0333 | [−0.1000, +0.0000] | b=0 c=1, p=1.0000 |

The first row is D23's caveat measured directly: a 60-deep fusion finds two more pages than a 50-deep
one at the same 20 slots (10 vs 8), in the expected direction but not significantly at n=30. The last
row is the other end of the same effect — at k=8 the deeper fusion is one item *worse* (5 vs 6), so
fusion depth trades small-k precision for deep recall and is not free.

### Verdict: k=8 stays the default

The pre-registered rule needed, at some K, a ≥ +6/30 gain over the k=8 baseline, McNemar p<0.05 with
a bootstrap CI excluding 0, and median context ≤ 10,000 tokens. No K passes:

| K | ≥ +6/30 | p<0.05, CI excludes 0 | ≤ 10,000 tokens | passes |
|---|---|---|---|---|
| 20 | +4 ✗ | p=0.1336 ✗ | 8,852 ✓ | **no** |
| 30 | +4 ✗ | p=0.1336 ✗ | 13,084 ✗ | **no** |
| 40 | +5 ✗ | p=0.0736 ✗ | 17,153 ✗ | **no** |
| 50 | +7 ✓ | p=0.0233 ✓ | 21,239 ✗ | **no** |
| 60 | +10 ✓ | p=0.0044 ✓ | 25,572 ✗ | **no** |

**Depth is the first lever here that demonstrably moves the product number** — 6/30 → 16/30 with
p=0.0044 — and it is rejected on price, not on effect: the significant depths need 2.1–2.6× the
pre-registered context budget, while the depths inside the budget buy +4/30 at p=0.13. That is a
different and more useful kind of negative than D21/D23/D25: the mechanism works, the cost is what
fails.

### What the shape says, and what it cannot

- The 20→30 plateau is an artefact of this ordering, not a law: the 16 reachable pages sit at ranks
  [1, 4, 5, 6, 8, 9, 10, 12, 13, 20] and then [38, 43, 48, 54, 57, 58], so no page exists between 21
  and 37. One 30-item ordering cannot distinguish "a threshold near slot 38" from "these questions
  cluster".
- The deep gains are mostly contract identification on boilerplate: governing law goes
  4 → 8 → 8 → 9 → 10 → 12 across 8/20/30/40/50/60, termination 1 → 2 → 2 → 2 → 3 → 4. Extra slots let
  the retriever pick the right agreement among near-identical clauses; they do not sharpen
  within-contract page ranking.
- Page-level only: a page in the top 60 can still produce a wrong answer. No answer was generated, so
  this says nothing about answer quality at a longer context — that needs quota.
- n=30: a 10-slot band is worth 1–3 items, so the middle of the curve is noisy by construction, even
  though the endpoints are not.
- Fusion depth is fixed at 60 and its effect is only probed at two points (k=8 and k=20), not swept.

Reproduce (no API key, no quota; ~90 s):

```bash
uv run python -m services.eval.run_eval --pool-depth 60 --k 60 --ks 8,20,30,40,50,60 --no-generate --tag depth60
uv run python -m services.eval.compare_runs docs/runs/20261130T081536Z-depth60.json docs/runs/20261129T101248Z-unscoped-hybrid.json --k 60
uv run python -m services.eval.compare_runs docs/runs/20261130T081536Z-depth60.json docs/runs/20261129T115722Z-unscoped-k20.json --k 20
```

## 2026-11-30 — Clause-level chunks: the same pages at a third of the context — adopted

Run files: `docs/runs/20261130T084706Z-clause60-fix.json` (clause index) and
`docs/runs/20261130T084526Z-depth60-fix.json` (page index, same protocol). Metric, comparisons and
adoption rule were fixed in **D27 before the clause index existed**. 30 gold items, unscoped hybrid,
per-signal pool 60, cut points 8/20/30/40/50/60, no generation, no quota. The clause index is the
same 50 PDFs and embedder with **160-token windows and 40-token overlap** instead of 510/50:
4,657 chunks over 1,024 of 1,025 pages, median 160 tokens.

| K | clause page | Wilson 95% | contract hit | median context tokens | page-chunk page |
|---|---|---|---|---|---|
| 8 | 6/30 (0.2000) | [0.095, 0.373] | 8/30 (0.2667) | 1,273 | 5/30 (3,657 tok) |
| 20 | 11/30 (0.3667) | [0.219, 0.545] | 15/30 (0.5000) | 3,133 | 10/30 (8,852 tok) |
| 30 | 13/30 (0.4333) | [0.274, 0.608] | 18/30 (0.6000) | 4,620 | 10/30 (13,084 tok) |
| 40 | **16/30 (0.5333)** | [0.361, 0.698] | 22/30 (0.7333) | **6,164** | 11/30 (17,153 tok) |
| 50 | 16/30 (0.5333) | [0.361, 0.698] | 23/30 (0.7667) | 7,684 | 13/30 (21,239 tok) |
| 60 | **17/30 (0.5667)** | [0.392, 0.726] | 24/30 (0.8000) | **9,169** | 16/30 (25,572 tok) |

`pool_page_recall@60` = 17/30; MRR@60 0.1167 (page chunks 0.0762).

### Paired, same 30 items

| comparison | clause | page chunks | diff | bootstrap 95% | McNemar |
|---|---|---|---|---|---|
| clause@60 vs page@60 | 17/30 | 16/30 | +0.0333 | [−0.1333, +0.2000] | b=4 c=3, p=1.0000 |
| clause@60 vs page@20 (equal tokens) | 11/30 | 10/30 | +0.0333 | [−0.1667, +0.2333] | b=5 c=4, p=1.0000 |
| clause@8 vs published page k=8 | 6/30 | 6/30 | 0.0000 | [−0.1667, +0.1667] | b=3 c=3, p=0.6831 |
| clause@40 vs page@20 (equal tokens, exploratory) | 16/30 | 11/30 | +0.1667 | [+0.0000, +0.3333] | b=6 c=1, p=0.1306 |

### Verdict (D27): adopted — clause-level corpus, default depth 40

All three pre-registered conditions hold. **Price:** 60 clause slots read 9,169 median tokens, 35.9%
of the page index's 25,572. **Parity at depth:** 17/30 vs 16/30, no significant loss (p=1.0000).
**No regression at the default:** 6/30 at k=8, identical to the published page-chunk number, for
1,273 tokens instead of 3,657.

The rule then picks the **smallest** depth in {40, 50, 60} within one item of the 60-slot result:
**K = 40**, 16/30 at 6,164 tokens. That is the new product default (`DEFAULT_CHUNK_TABLE =
"chunks_clause"`, `DEFAULT_K = 40`), and it is the first setting measured here that beats the old
default on both axes: 16/30 against 6/30, for ~1.7× the tokens of k=8 rather than ~7×.

### Two things that went against expectation

- **Finer chunks did not cost contract identification.** The pre-registered guess was that 160-token
  windows would lose the context that identifies a contract (12–15/30 at 60 slots). Measured: 24/30
  contracts at 60 slots against 22/30 for page chunks, and more gold pages. A 510-token window
  averages the governing-law sentence with unrelated text; a 160-token window can be mostly the
  clause, so both signals rank it higher.
- **Not a slot-crowding artefact.** The pre-registered check: the clause pool spans a median 49.5
  distinct pages of its 60 slots against 54.0 for page chunks. It covers *fewer* pages and finds
  *more* gold ones.

### A harness defect this measurement exposed

pgvector's HNSW returns at most `hnsw.ef_search` rows, which defaults to **40**, so every request
for more silently got 40 dense candidates. On the page index the lexical signal still filled the
60-slot fusion, so D26's published numbers reproduce exactly with the cap raised
(`docs/runs/20261130T084526Z-depth60-fix.json`). On the clause index it did not: termination
questions received a 44-slot pool, and the pre-fix run (`docs/runs/20261130T083506Z-clause60.json`)
credited **18/30** at 60 slots. With `db.ensure_ef_search` raising the cap the honest number is
**17/30** — one item lower, because dense candidates at ranks 41–60 take RRF weight and reorder the
fusion. Both files are committed; 18/30 is the size of the bug, not a result.

### Caveats

- One window size (160/40), one fusion (RRF k=60), one embedder, n=30 — one item is 3.3 points.
  Other sizes are unmeasured and would be a new pre-registration.
- The parity evidence is "no measurable loss at a third of the tokens", not a win: clause@60 vs
  page@60 is +1 item with p=1.0.
- Page-level only. **Answer quality at the new 40-slot default is unmeasured** — two generation
  attempts on 2026-11-30 answered nothing because the free tier's daily allowance was spent (see
  the section at the end of this file). The 40-slot prompt's generation latency is also unmeasured.
- Latency under concurrency remains unmeasured (single-threaded: 92.0 s for 30 retrieval-only items).

Reproduce (no API key, no quota; ~150 s, after `make ingest && make embed` builds both corpora):

```bash
uv run python -m services.eval.run_eval --chunk-table chunks_clause --pool-depth 60 --k 60 \
    --ks 8,20,30,40,50,60 --no-generate --tag clause60
uv run python -m services.eval.compare_runs docs/runs/20261130T084706Z-clause60-fix.json \
    docs/runs/20261130T084526Z-depth60-fix.json --k 60
```

## 2026-11-30 — Generation at the 40-slot clause default: **not measured** (quota), prompt budget fixed

D27 adopted the clause index at K=40 with answer quality left as `TODO`; the measurement was
pre-registered in **D28** on the first 20 gold items — the same subset as D24's oracle run — so the
two could be paired item by item. It produced no answer on 2026-11-30. Both attempts are committed
because the provider outcome is itself a measurement:

| run file | requests | answered | failures |
|---|---|---|---|
| `docs/runs/20261130T123335Z-clause40-answers.json` | 34 | **0/20** | 7 × `503 UNAVAILABLE` (each retried 3×), then 13 × 429 |
| `docs/runs/20261130T123759Z-clause40-answers.json` | 20 | **0/20** | 20 × 429: `limit: 20 ... per day ... retry in 19h22m` |

**There are no answer metrics at the clause default, and none are quoted.** `answer_coverage =
0.0` is the coverage of each attempt, not a property of the model; the answer-side rates in both
files are 0 by construction (nothing was answered) and must not be read as model behaviour. D24's
oracle numbers remain the project's only answer measurement. The first attempt's retrieval block is
real — `recall@40` = 8/20 on this subset — but it is a 20-item subset and is not a revision of
D27's 30-item 16/30.

### What the free tier actually enforces (measured)

- **20 generate requests/day**, named in the 429 body (`limit: 20`, "per day").
- **5 generate requests/minute**, named in the earlier 429 body (`limit: 5`, "per minute",
  "Please retry in 49.1s").
- **A failed call counts against the daily allowance.** Attempt 1 made 34 generation calls (7
  items × 3 retries + 13 items × 1) without writing an answer, and attempt 2 met the daily wall on
  every item.

### Harness defects found here, fixed and recorded

- The adapter read every 429 as the daily wall, so the first attempt abandoned 13 items over a
  per-minute cap. It now retries a 429 after the provider's own delay unless its text says
  "per day", and never retries the daily wall. The eval sets `max_attempts = 1` so retries cannot
  spend another item's request.
- **A one-shot call still waited, then failed vaguely.** With `max_attempts = 1` the adapter
  slept the per-minute 429's own delay (**50.1 s** measured, no API call) and reported
  `no response after 1 attempts`; a lone 503 slept 4.0 s the same way. It now raises immediately
  when no attempt remains, so the eval's one-shot mode fails fast and reports the provider's error
  text. A 503 or per-minute 429 under the full budget still retries (3 calls, 4 s then 8 s); the
  daily wall is still final on the first call.
- **The prompt budget did not cover the API's `MAX_K = 60`.** `build_prompt` caps context at
  `MAX_CONTEXT_CHARS`, a constant written for k=8 page chunks. Its first correction (14,000 →
  **40,000** chars) was sized on the 40-slot default: 40-slot clause prompts measure **33,744–35,250
  chars** and 14,000 delivered **19 of 40 passages** (the 19th truncated) while reporting 40 hits.
  At k=60 the prompts measure **50,647–52,244 chars**, so 40,000 still delivered only **53–55 of
  60**. The cap is now **56,000** chars (~15k tokens including labels), measured offline to deliver
  **60 of 60** at k=60 and 40 of 40 at k=40. k=8 prompts (~5.1k chars) are unaffected and no
  retrieval number changes.

### What is still unmeasured

Answer quality and citation usefulness at K=40, generation latency with ~6.2k passage tokens, and
any comparison with the oracle answers. The pre-registered run is one command after the allowance
returns (2026-12-01 ≈08:00 UTC), with every rate published over all 20 items and compared to the
oracle run on the items both answered:

```bash
uv run python -m services.eval.run_eval --mode retrieval --chunk-table chunks_clause \
    --k 40 --limit 20 --tag clause40-answers
```

## 2026-11-30 — Retrieval latency under concurrency at the adopted default (D29)

Run file: `docs/runs/20261130T165909Z-latency40.json`. Retrieval only — one
`retrieve(question, k=40, retriever="hybrid", table="chunks_clause")` call per request, the same
function `/ask` calls; no generation, no API key, no quota. Metric, protocol, readings and the
invalidation rule were fixed in **D29 before the first attempt**; the invalidation rule was
restated in **D29's amendment before this run**, and the file records the validity block it was
judged against.

30 frozen gold questions × 3 passes = **90 requests per configuration**, 8 configurations
(2 connection arms × W ∈ {1, 2, 4, 8}), **720 requests, 0 errors, wall 1,441.3 s**. Percentiles are
nearest-rank on the sorted sample, so every value below is an observed request.

| workers | `reused` p50 | p95 | p99 | req/s | `per_request` p50 | p95 | p99 | req/s |
|---|---|---|---|---|---|---|---|---|
| 1 | **1,729.9 ms** | 4,050.5 | 6,711.4 | 0.48 | **4,552.8 ms** | 8,623.3 | 19,143.6 | 0.19 |
| 2 | 2,364.5 | 5,713.7 | 7,808.6 | 0.71 | 5,226.4 | 9,466.5 | 13,476.4 | 0.37 |
| 4 | 2,419.8 | 6,065.8 | 8,907.5 | 1.32 | 4,720.6 | 8,023.7 | 13,101.5 | 0.78 |
| 8 | 2,747.6 | 9,084.3 | 21,571.1 | 1.68 | 6,828.9 | 15,376.4 | 22,302.3 | 0.97 |

`reused` = one connection per worker for all its requests (a warm pool); `per_request` = a
connection opened and closed per request, which is what `/ask` does today. Wall per configuration
was 187.2 / 127.0 / 68.0 / 53.6 s (`reused`) and 462.7 / 244.3 / 115.3 / 92.7 s (`per_request`).

### The three pre-registered readings, judged

| reading (fixed in D29) | measured | verdict |
|---|---|---|
| throughput(W=4)/throughput(W=1) < 2 ⇒ capacity is not worker-limited on this host | **2.75×** (1.32 / 0.48 req/s); **3.50×** at W=8 | **not triggered** — threads do buy throughput, but sublinearly |
| `per_request` p50 > 2× `reused` p50 at the same W ⇒ connection setup dominates | **2.63×** at W=1 (4,552.8 vs 1,729.9 ms); 1.95× at W=4, 2.49× at W=8 | **triggered** — pooling is the first lever, ahead of anything inside the query |
| p95/p50 > 3 within a configuration ⇒ the tail is unstable on this link | 2.34 / 2.42 / 2.51 / **3.31** (`reused` W=1…8); 1.89 / 1.81 / 1.70 / 2.25 (`per_request`) | **triggered at `reused` W=8 only** |

What that means in one paragraph: at the product's default depth a warm-pool request is **1.7 s at
p50 and 4.1 s at p95 on one worker**, and four concurrent requests cost **2.4 s p50** while
delivering 2.75× the single-worker throughput. Opening a connection per request roughly
**doubles or worse** the p50 — the same work, a 2.6× wait — so a request-pool in `/ask` is worth more
than any retrieval tuning at this depth, and the *tail*, not the median, is what degrades with
concurrency: at 8 workers the p99 reaches 21.6 s. None of this changes a retrieval number; it is
the cost side of the adopted default.

### Validity: 715 of 720 requests returned the identical passage set

The amended rule (D29): zero errors and ≥ 99% set equality against a serial baseline. The run
records `set_equivalence_rate = 0.9931` (715/720), `order_equivalence_rate = 0.9931`, 0 errors, and
`valid: true`. The five differing requests were `reused` W=2 (2 of 90), `reused` W=8 (1 of 90),
`per_request` W=8 (2 of 90), each named in the run file with both chunk-id hashes. The first full
attempt failed the original exact-sequence rule on one request and was **never published**; that
file stays in the gitignored `services/eval/runs/`.

The five are not noise, and chasing them found a real defect:

- The gold set asks only **two** distinct questions (15 governing-law items share one text, 15
  termination items the other), and each differing request returned a *second, stable* result for
  its own question text — so the query embedding, not the question, was the variable.
- The embedding is not it: 240 concurrent encodes of one question from 8 threads produced **one**
  digest, identical to the serial one.
- The dense pool depth is. `ensure_ef_search` sets `hnsw.ef_search` with `set_config(..., false)` —
  a **session** GUC — in a different autocommit statement from the scan that needs it, on the
  Neon **`-pooler`** (transaction-pooling) endpoint this project uses. Session state does not
  reliably belong to the backend that runs the scan: a "fresh" client connection read back
  `hnsw.ef_search = 50`, a value another connection had left behind, and one of the two
  alternative result sets is reproduced **exactly** by a 40-deep dense pool (pgvector's default),
  while the fused top-40 changes again at 55–60. So the effective pool depth of a request can be
  40, 50 or 60 depending on which pooled backend serves it — at the adopted default, silently.
- A 40-row dense pool is *less* database work than a 50-row one, so this cannot inflate a latency
  number; it is recorded as a **retrieval defect**, not a timing one, and it is why this run is
  published at 99.31% rather than 100%.

### Caveats, fixed before measuring and unchanged

One Windows 11 host (16 logical CPUs), CPU-only `bge-small-en-v1.5`, Neon free tier over the public
internet, measurements in-process (no uvicorn, no HTTP, no server-side framework overhead). Absolute
values belong to this machine and this link, and they move with whatever else the host and the
link are doing, so treat them as a shape (W=1 ≈ 1.7 s, pooling worth ~2.6×, sublinear scaling, a
long tail) and not as a service level for a deployment. No generation was timed: the user-facing
wait is dominated by generation (medians 64 s at k=8 and 183 s oracle), not by this 2 s. n=90 per
configuration, so p95 and p99 are 5 and 1 requests deep respectively.

Reproduce (no API key, no quota; ~24 min):

```bash
uv run python -m services.eval.run_latency --tag latency40
```

---

## 2026-12-01 — Retrieval latency under concurrency, fixed `hnsw.ef_search` path (D30)

Run file: `docs/runs/20261201T133352Z-latency40.json`. Retrieval only — one
`retrieve(question, k=40, retriever="hybrid", table="chunks_clause")` call per request, the same
function `/ask` calls; no generation, no API key, no quota. Metric, protocol and readings are
identical to D29; the invalidation rule is D29's amended rule carried forward. The code change
was pre-registered in **D30 before the run** and is the only difference from D29: `hnsw.ef_search`
is now set transaction-local (`set_config(..., true)`) inside the same transaction as the scan that
needs it (`packages/core/db.py`, `ensure_ef_search` converted to a context manager; callers
`db.search`, `db.document_dense_scores`, `db.candidate_dense_ranked` run their SELECT inside it).

30 frozen gold questions × 3 passes = **90 requests per configuration**, 8 configurations
(2 connection arms × W ∈ {1, 2, 4, 8}), **720 requests, 0 errors, wall 1,507.4 s**. Percentiles are
nearest-rank on the sorted sample, so every value below is an observed request.

| workers | `reused` p50 | p95 | p99 | req/s | `per_request` p50 | p95 | p99 | req/s |
|---|---|---|---|---|---|---|---|---|
| 1 | **2,461.4 ms** | 4,936.7 | 8,863.4 | 0.36 | **4,245.3 ms** | 7,984.7 | 11,550.6 | 0.21 |
| 2 | 3,064.7 | 8,527.7 | 47,186.8 | 0.42 | 3,907.9 | 6,966.9 | 10,739.6 | 0.44 |
| 4 | 2,613.5 | 7,773.6 | 9,814.4 | 1.15 | 3,727.4 | 8,722.0 | 12,960.8 | 0.85 |
| 8 | 1,835.2 | 6,182.2 | 10,395.5 | 2.77 | 3,542.0 | 7,682.6 | 9,814.8 | 1.77 |

`reused` = one connection per worker for all its requests (a warm pool); `per_request` = a
connection opened and closed per request, which is what `/ask` does today. Wall per configuration
was 246.6 / 214.9 / 78.5 / 32.5 s (`reused`) and 436.8 / 204.9 / 106.2 / 50.8 s (`per_request`).

### The three pre-registered readings, judged

| reading (fixed in D29/D30) | measured | verdict |
|---|---|---|
| throughput(W=4)/throughput(W=1) < 2 ⇒ capacity is not worker-limited on this host | **3.19×** (1.15 / 0.36 req/s); **7.69×** at W=8 | **not triggered** — threads buy throughput, sublinearly at W=2 (1.17×) then superlinearly |
| `per_request` p50 > 2× `reused` p50 at the same W ⇒ connection setup dominates | **1.72×** at W=1 (4,245.3 vs 2,461.4 ms); 1.43× at W=2, 1.43× at W=4, 1.93× at W=8 | **not triggered** — pooling still helps, but less than in D29's run |
| p95/p50 > 3 within a configuration ⇒ the tail is unstable on this link | 2.01 / 2.78 / 2.97 / **3.37** (`reused` W=1…8); 1.88 / 1.78 / 2.34 / 2.17 (`per_request`) | **triggered at `reused` W=8 only** |

What that means in one paragraph: at the product's default depth a warm-pool request is **2.5 s at
p50 and 4.9 s at p95 on one worker**, and four concurrent requests cost **2.6 s p50** while
delivering 3.19× the single-worker throughput. Opening a connection per request still costs
~1.7× the p50 — the same work, a 1.7× wait — so a request-pool in `/ask` remains worth more than
any retrieval tuning at this depth, though the gap narrowed against D29's run. The tail is still the
cost that degrades with concurrency: at 8 workers the p99 reaches 10.4 s, and at 2 workers one
request took 47.2 s. None of this changes a retrieval number; it is the cost side of the adopted
default measured on the fixed path.

### Validity: 720 of 720 requests returned the identical passage set

The amended rule (D29/D30): zero errors and ≥ 99% set equality against a serial baseline. The run
records `set_equivalence_rate = 1.0000` (720/720), `order_equivalence_rate = 1.0000`, 0 errors, and
`valid: true`. This is the intended outcome of the fix: the transaction-local setting removes the
only identified cause of the 5 differing sets in D29's run, and the concurrent sets now match the
serial baseline exactly.

### Comparison with D29 (same protocol, different code path)

D29's numbers are published as the **defective** path's measurement; D30's as the **fixed** path's.
They are not a like-for-like speedup comparison — D30 adds a `BEGIN`/`COMMIT` per dense scan that
D29 did not pay — and absolute values move with host and link. The honest comparison is on
correctness, not latency:

| quantity | D29 (defective) | D30 (fixed) |
|---|---|---|
| set-equivalence rate | 0.9931 (715/720) | **1.0000 (720/720)** |
| differing sets | 5 | **0** |
| errors | 0 | 0 |
| valid | true | true |

Latency did move, in both directions and at different workers, which is consistent with the
pre-registered expectation that the explicit transaction changes the path: `reused` W=1 p50 rose
from 1,729.9 ms to 2,461.4 ms, while W=8 p50 fell from 2,747.6 ms to 1,835.2 ms; `per_request`
W=1 p50 fell from 4,552.8 ms to 4,245.3 ms. Treat the shape (pooling worth ~1.7×, sublinear
scaling at low W, a long tail) as the durable claim, not any single millisecond.

### Caveats, fixed before measuring and unchanged

One Windows 11 host (16 logical CPUs), CPU-only `bge-small-en-v1.5`, Neon free tier over the public
internet, measurements in-process (no uvicorn, no HTTP, no server-side framework overhead). Absolute
values belong to this machine and this link, and they move with whatever else the host and the
link are doing, so treat them as a shape and not as a service level for a deployment. No generation
was timed: the user-facing wait is dominated by generation (medians 64 s at k=8 and 183 s oracle),
not by this 2 s. n=90 per configuration, so p95 and p99 are 5 and 1 requests deep respectively.
D30's wall clock is 1,507.4 s against D29's 1,441.3 s, consistent with the added transaction.

Reproduce (no API key, no quota; ~25 min):

```bash
uv run python -m services.eval.run_latency --tag latency40
```

---

## 2026-12-01 — API `/ask` with a connection pool: ~2× the p50 of per-request connects (D31)

Run file: `docs/runs/20261201T143118Z-api-latency40.json`. This is the first latency run over
HTTP: a real uvicorn process on 127.0.0.1 serves `POST /ask`, generation is disabled
(`GEMINI_API_KEY` empty), and the client keeps one HTTP connection per worker so the variable is
the server's database connection, not client TCP setup. Protocol, arms and the pre-registered
reading were fixed in **D31 before the run**; the invalidation rule is D29's amended rule carried
forward.

30 frozen gold questions × 3 passes = 90 requests per configuration, 2 arms × W ∈ {1, 2, 4, 8} =
720 requests, **0 errors, wall 1,375.2 s**. `http_ms` is the client wall around the full request
and response; `retrieval_ms` is the server handler's own timer, which starts after `get_conn`
yields and therefore excludes connection acquisition.

| workers | pool http p50 | p95 | p99 | pool server p50 | no-pool http p50 | p95 | p99 | no-pool server p50 |
|---|---|---|---|---|---|---|---|---|
| 1 | **1,962.8 ms** | 2,940.5 | 7,322.7 | 1,961.0 | **4,194.0 ms** | 6,227.0 | 10,940.0 | 2,225.0 |
| 2 | **1,745.0** | 4,116.6 | 4,909.1 | 1,743.0 | **3,475.9** | 6,247.3 | 7,065.5 | 1,894.0 |
| 4 | **1,868.7** | 4,079.3 | 5,423.9 | 1,809.0 | **3,297.4** | 5,969.0 | 6,826.5 | 1,760.0 |
| 8 | **2,300.9** | 7,211.3 | 12,465.6 | 2,292.0 | **4,334.9** | 7,865.3 | 11,751.7 | 2,103.0 |

Throughput (req/s): pool 0.46 / 0.97 / 1.79 / 2.25; no-pool 0.22 / 0.50 / 1.04 / 1.56. Wall per
configuration: pool 195.0 / 92.9 / 50.2 / 40.0 s; no-pool 405.5 / 180.6 / 86.4 / 57.7 s.

### The causal comparison: same code, same HTTP layer

| workers | pool http p50 | no-pool http p50 | pool / no-pool | speedup | pool server p50 | no-pool server p50 | server ratio |
|---|---|---|---|---|---|---|---|
| 1 | 1,962.8 | 4,194.0 | 0.47 | **2.14×** | 1,961.0 | 2,225.0 | 0.88 |
| 2 | 1,745.0 | 3,475.9 | 0.50 | **1.99×** | 1,743.0 | 1,894.0 | 0.92 |
| 4 | 1,868.7 | 3,297.4 | 0.57 | **1.76×** | 1,809.0 | 1,760.0 | 1.03 |
| 8 | 2,300.9 | 4,334.9 | 0.53 | **1.88×** | 2,292.0 | 2,103.0 | 1.09 |

The server-side p50 is within 12% across arms while the client-side p50 differs by 1.8-2.1×. That
is the mechanism, not a coincidence: the handler's timer starts after the dependency has acquired
a connection, so the pool's gain is entirely connect/TLS acquisition, not retrieval.

### Pre-registered reading, judged

| reading (fixed in D31) | measured | verdict |
|---|---|---|
| W=1 pool p50 lower than no-pool | 1,962.8 < 4,194.0 ms (ratio 0.47) | **confirmed** |
| W=2/4/8 pool not slower | 0.50 / 0.57 / 0.53 | **confirmed** |
| gap expected smaller than D30's 1.72× in-process ratio | measured 1.76-2.14× | **sign right, size wrong** — the pool removes more than D30's in-process gap suggested; reported as measured |

### Against D30 (reference, not like-for-like)

D30 measured `retrieve()` in-process with `reused` and `per_request` connections. This run adds
the HTTP layer and the pool's checkout/return, so the ratios below are context, not a claim:

| workers | pool API p50 | D30 `reused` p50 | ratio | no-pool API p50 | D30 `per_request` p50 | ratio |
|---|---|---|---|---|---|---|
| 1 | 1,962.8 | 2,461.4 | 0.80 | 4,194.0 | 4,245.3 | 0.99 |
| 2 | 1,745.0 | 3,064.7 | 0.57 | 3,475.9 | 3,907.9 | 0.89 |
| 4 | 1,868.7 | 2,613.5 | 0.72 | 3,297.4 | 3,727.4 | 0.88 |
| 8 | 2,300.9 | 1,835.2 | 1.25 | 4,334.9 | 3,542.0 | 1.22 |

At W=8 both arms are ~1.2× slower than their D30 counterparts, so that row is host/link weather,
not a pool effect; the within-run W=8 comparison (1.88×) is the one to read.

### Validity: 720 of 720 requests returned the identical passage set

Both arms: 0 errors, 0 differing sets, `set_equivalence_rate = 1.0000`, `order_equivalence_rate =
1.0000`; `valid: true` for each arm and for the run. The pool returns the same rows as the
per-request path, so this is an implementation change, not a retrieval change.

### Caveats

One Windows 11 host (16 logical CPUs), CPU-only `bge-small-en-v1.5`, Neon free tier over the public
internet, one uvicorn worker. The client keeps one HTTP connection per worker and reconnects once
on a transport error; the server's DB connection is the variable. No generation was timed: `/ask`
returns citations with `answer_error` because the server is started with an empty key. n=90 per
configuration, so p95/p99 are 5 and 1 requests deep. The absolute values belong to this machine and
link; read the within-run ratio, not the milliseconds.

Reproduce (no API key, no quota; ~23 min):

```bash
uv run python -m services.eval.run_api_latency
```

## 2026-12-02 — First retrieval run on the six-type gold set

Run file: `docs/runs/20261202T175117Z-sixtype-retrieval.json` (tag `sixtype-retrieval`).

| field | value |
|---|---|
| date (UTC) | 2026-12-02T17:51:17Z |
| retriever | hybrid (dense + BM25 via RRF), no rerank, no filters (D19) |
| embed model | `BAAI/bge-small-en-v1.5` (384d, L2-normalised) |
| corpus | CUAD, 4657 clause-level chunks (`chunks_clause`), 27 run files in `services/eval/runs` lineage |
| gold set | `datasets/gold-extractive.jsonl`, 30 items (5 per clause × 6 clause types), sha256 `86197ff…89e586`, built 2026-12-02T17:25:02Z (D33) |
| k | 40 |
| generation | **none** — `--no-generate`; answer metrics unmeasured (0 answered) |
| cost | $0.00 — no API calls |

| metric | value |
|---|---|
| recall@1 | **0.0667** (2/30) |
| recall@3 | **0.1333** (4/30) |
| recall@8 | **0.2000** (6/30) |
| recall@40 | **0.3667** (11/30) |
| doc_recall@40 (right contract, any page) | **0.7667** (23/30) |
| page_or_adjacent@40 | **0.4667** (14/30) |
| identified@40 | 23 |
| clause_recall_given_contract@40 | **0.4783** |
| MRR@40 | **0.1198** |
| page miss but doc hit | 12 |
| wall clock | 76.5 s |

### Per-clause breakdown (n = 5 each)

| clause | recall@1 | recall@3 | recall@8 | recall@40 | doc_recall@40 | page_or_adj@40 | identified@40 | clause_recall_given_contract@40 | MRR@40 |
|---|---|---|---|---|---|---|---|---|---|
| governing_law | 0.2000 | 0.2000 | 0.4000 | 0.6000 | 0.8000 | 0.6000 | 4 | 0.7500 | 0.2315 |
| termination_for_convenience | 0.2000 | 0.2000 | 0.2000 | 0.2000 | 0.8000 | 0.2000 | 4 | 0.2500 | 0.2000 |
| cap_on_liability | 0.0000 | 0.0000 | 0.0000 | 0.4000 | 0.8000 | 0.4000 | 4 | 0.5000 | 0.0186 |
| change_of_control | 0.0000 | 0.0000 | 0.2000 | 0.6000 | 0.8000 | 0.8000 | 4 | 0.7500 | 0.0685 |
| ip_ownership_assignment | 0.0000 | 0.2000 | 0.2000 | 0.2000 | 0.8000 | 0.6000 | 4 | 0.2500 | 0.1000 |
| non_compete | 0.0000 | 0.2000 | 0.2000 | 0.2000 | 0.6000 | 0.2000 | 3 | 0.3333 | 0.1000 |

### Notes

- This is the first retrieval measurement on the rebuilt six-type gold set (D33); it is not comparable to the prior two-type runs (different gold set, different corpus chunking).
- Retrieval is unscoped (`--scope unscoped`): the whole clause corpus is searched, no contract filter.
- doc_recall@40 is strong (0.77) but page-level recall@40 is 0.37: the retriever finds the right contract in 23/30 cases but lands on the right page in only 11/30. This matches the doc-vs-page gap pattern noted in the 2026-11-28 baseline.
- Per-clause spread is wide: `governing_law` leads (0.60 recall@40) while `termination_for_convenience`, `ip_ownership_assignment` and `non_compete` trail (0.20). All clause types show doc_recall@40 >= 0.60, so the gap is mostly page selection, not contract identification.
- Answer metrics are unmeasured (retrieval only, no generation); no API calls, no quota consumed.


## 2026-12-02 — Audit of the 12 page-miss/doc-hit items + scoped-retrieval ablation

### Audit of the 12 page-miss / doc-hit items

Run file audited: `docs/runs/20261202T175117Z-sixtype-retrieval.json` (the six-type unscoped run).

Tool: `services/eval/audit_pages.py`. For each of the 12 items where the retriever found the right
contract (doc_rank <= 40) but never the expected page, it checks whether the `expected_page` is
wrongly derived, and whether any retrieved hit is a continuation page of the same clause.

| item | clause | doc_rank | expected_page | derivation correct? | retrieved hit pages | verdict |
|---|---|---|---|---|---|---|
| g002 | termination_for_convenience | 40 | 7 | yes | 12 (other) | neither |
| g003 | cap_on_liability | 40 | 7 | yes | 12 (other) | neither |
| g004 | change_of_control | 23 | 15 | yes | 16, 9 (other) | neither |
| g007 | governing_law | 1 | 11 | yes | 9, 9 (other) | neither |
| g008 | termination_for_convenience | 37 | 14 | yes | 21 (other) | neither |
| g009 | cap_on_liability | 40 | 9 | yes | 12 (other) | neither |
| g014 | termination_for_convenience | 33 | 16 | yes | 24 (other) | neither |
| g017 | ip_ownership_assignment | 2 | 12 | yes | 13 (other) | neither |
| g023 | ip_ownership_assignment | 2 | 14 | yes | 13 (other) | neither |
| g024 | non_compete | 3 | 19 | yes | 22 (other) | neither |
| g029 | ip_ownership_assignment | 8 | 12 | yes | 5, 18, 7, 2 (other) | neither |
| g030 | non_compete | 3 | 20 | yes | 22 (other) | neither |

Result: **0 of 12 had a wrongly derived page**; **0 continuation hits**; all 12 are genuine
retrieval misses on a different page of the same contract. Fixing `expected_page` derivation
does **not** lift recall@40. Continuation-aware hits for the run stay at 11 exact + 0 continuation
= 11/30 = 0.3667.

### Scoped-retrieval ablation

Run file: `docs/runs/20261202T180110Z-sixtype-scoped.json` (tag `sixtype-scoped`), `--scope scoped`
(contract is known to the retriever), same gold set and k=40.

| metric | unscoped (0.3667) | scoped | delta |
|---|---|---|---|
| recall@1 | 0.0667 | **0.4000** | +0.3333 |
| recall@3 | 0.1333 | **0.6667** | +0.5333 |
| recall@8 | 0.2000 | **0.8333** | +0.6333 |
| recall@40 | 0.3667 | **1.0000** | +0.6333 |
| doc_recall@40 | 0.7667 | 1.0000 | +0.2333 |
| page_or_adjacent@40 | 0.4667 | 1.0000 | +0.5333 |
| identified@40 | 23 | 30 | +7 |
| MRR@40 | 0.1198 | **0.5465** | +0.4267 |
| page miss but doc hit | 12 | 0 | -12 |

Conclusion: with the contract known, page-level recall@40 is perfect (1.0). The bottleneck in the
unscoped run is **contract identification**, not page selection. A two-stage retriever (rank
contracts first, then chunks inside the top-N, D21) is the highest-value next retrieval change:
it can in principle lift recall@40 from 0.37 toward 1.0, and MRR@40 from 0.12 toward 0.55.

## 2026-12-03 — Two-stage retriever (rank contracts, then chunks) measurement

The two-stage path is implemented in `packages/core/retrieve.py` (`identify_contracts` +
`retrieve(candidate_docs=N)`) and exposed in the eval runner as `--candidate-docs N`. Stage 1
ranks contracts by RRF of (mean cosine of each contract's best 5 chunks) and (ts_rank over
the whole document text); stage 2 retrieves chunks only inside the top-N contracts.

Measured on the six-type gold set (30 items), `chunks_clause`, hybrid, k=40, ks 40 (and 1/3/8
for N=20), no API calls. Unscoped baseline and scoped ceiling from prior runs.

| configuration | candidate docs | recall@40 | doc_recall@40 | page_or_adj@40 | identified@40 | MRR@40 | page_miss_doc_hit |
|---|---|---|---|---|---|---|---|
| unscoped (baseline) | — | 0.3667 | 0.7667 | 0.4667 | 23 | 0.1198 | 12 |
| two-stage N=10 | 10 | 0.2667 | 0.4333 | — | 13 | 0.1004 | 5 |
| two-stage N=15 | 15 | 0.3000 | 0.5000 | — | 15 | 0.0995 | 6 |
| two-stage N=20 | 20 | **0.4000** | 0.6333 | 0.4667 | 19 | 0.1038 | 7 |
| two-stage N=30 | 30 | 0.3333 | 0.7000 | 0.4333 | 21 | 0.1193 | 11 |
| scoped (ceiling) | contract known | 1.0000 | 1.0000 | 1.0000 | 30 | 0.5465 | 0 |

For N=20 the full depth curve: recall@1 0.0333, @3 0.1333, @8 0.2333, @40 0.4000.

Conclusion: the two-stage path does **not** lift MRR@40 (best 0.1038 vs unscoped 0.1198) and lifts
recall@40 only marginally (+0.0333 at N=20). It remains far from the scoped ceiling
(1.0000 / 0.5465). Root cause is stage 1: contract identification ranks the gold contract
between 1st and 48th (median ~20) for these generic clause questions, so narrowing to the
top-20 candidate set still drops 11 of 30 gold contracts and dilutes page ranking. Improving
stage 1 (e.g. a learned or clause-aware contract ranker, or query expansion from the clause
type) is the prerequisite; the chunk-level two-stage cannot reach the scoped ceiling on its own.

## 2026-12-03 — Stage-1 improvement attempts (clause-aware / learned ranker)

Tried to lift stage-1 contract identification above the baseline (18/30 gold contracts in the
top-20) using the candidate approaches named in the request, measured as "gold contract in
top-20 of stage 1" on the six-type gold set (30 items, 13 distinct contracts).

| approach | top-20 identified | notes |
|---|---|---|
| baseline: RRF(mean of top-5 chunks dense, doc lexical) | 18/30 | current `identify_contracts` |
| DOC_CHUNKS 3 / 10 / 20 | 17 / 17 / 15 | 5 is best |
| max (top-1 chunk) instead of mean-5 | 16/30 | worse |
| cross-encoder on best dense chunk | 2/6 unique q | poor |
| cross-encoder on top-3 dense chunks | 3/6 unique q | poor |
| chunk-frequency (count of chunks in top-50/200) | 18/30 | ties baseline |
| clause-label as the query | 19/30 | requires knowing the clause |
| question + clause label | 14/30 | worse |
| clause-aware query expansion (added terms) | 12-14/30 | worse |
| union (baseline + chunk-distinct top-20) | 19/30 | +1, but full run did not lift recall/MRR |
| two-stage N=20 with clause-aware signal | recall@40 0.30, MRR 0.0984 | worse than without (0.40 / 0.1038) |

Conclusion: none of the tried improvements lifts stage-1 identification meaningfully; the baseline
(mean of top-5 chunks fused with whole-document lexical) remains the best at 18/30. Cross-encoder
reranking is both slower and worse on this corpus. Clause-aware signals require knowing the clause
type, which is not available at query time, and even with it the gain is marginal (+1). Reaching
the scoped ceiling (recall@40 1.0 / MRR@40 0.5465) needs a stronger contract ranker (e.g. a
learned ranker trained on clause-labelled contracts, or query expansion driven by a clause
classifier) rather than tweaks to the current aggregation. No code change retained; the
baseline `identify_contracts` is unchanged.

## 2026-12-03 — Span-level retrieval metric and miss taxonomy: the misses are stage 1 (18) and chunking (6), not the gold set

`recall@k` only asks whether a retrieved chunk cites the gold page, which any chunk from that page
satisfies. The span metric (D34) asks the stricter question the product needs: is a retrieved chunk
carrying the **annotated clause itself**? Chunks are exact substrings of the page, so containment
is the right test, not a paraphrase score. `services/eval/diagnose_spans.py` then classifies every
miss by checking the gold span against the run's own chunk table.

### Span metrics

Run files: `docs/runs/20261203T171217Z-sixtype-span40.json` (unscoped, tag `sixtype-span40`) and
`docs/runs/20261203T171042Z-sixtype-scoped-span.json` (scoped, `--scope scoped`). Six-type gold
set, `chunks_clause`, hybrid, k=40, no generation, no API calls.

```
uv run python -m services.eval.run_eval --mode retrieval --no-generate --ks 40 --tag sixtype-span40
uv run python -m services.eval.run_eval --mode retrieval --no-generate --scope scoped --ks 40 \
    --tag sixtype-scoped-span
```

| metric | unscoped | scoped (contract known) |
|---|---|---|
| `recall@40` (page) | 0.3667 (11/30) | 1.0000 (30/30) |
| `doc_recall@40` (contract) | 0.7667 (23/30) | 1.0000 (30/30) |
| **`span_recall@40`** | **0.2000 (6/30)** | **0.8000 (24/30)** |
| `span_recall_given_doc@40` | 0.2609 (6/23) | 0.8000 (24/30) |
| `span_recall_given_page@40` | 0.5455 (6/11) | 0.8000 (24/30) |
| `span_mrr@40` | 0.0722 | 0.3092 |
| `span_coverage@40` | 0.5229 | 0.9554 |
| chunking ceiling on `span_recall` | 0.8000 (24/30) | 0.8000 (24/30) |

Three things follow directly.

- **Only 6 of 11 page hits carry the clause.** Even when the page is found, the retrieved chunk is
  usually a different window of it; `span_recall_given_page@40` is 0.5455 and mean single-chunk
  coverage is about half the span.
- **Scoped span recall stops at exactly the chunking ceiling.** With the contract known, page
  recall is 1.0000 but span recall is 0.8000 — the same 24/30. The remaining six cannot be
  retrieved at any k with this chunking, so scoping cannot fix them.
- **`span_mrr@40` 0.3092 scoped vs 0.0722 unscoped** shows the ordering loss is contract
  competition, not a weak chunk score: given a contract, the span chunk lands at a median rank
  much shallower than 40.

### Failure taxonomy

Tool: `uv run python -m services.eval.diagnose_spans --run <run> --json <path>`.
Evidence: `docs/runs/20261202T175117Z-span-taxonomy.json` (unscoped) and
`docs/runs/20261203T171042Z-scoped-span-taxonomy.json` (scoped).

| bucket | items | doc_rank of the gold contract | page hit @40 | span hit once scoped |
|---|---|---|---|---|
| `span_hit` | 6 | 1, 1, 2, 15, 15, 31 | 6 | 6/6 |
| `wrong_contract` | 6 | not in top 40 at all | 0 | **6/6** |
| `contract_crowding` | 12 | 1, 2, 3, 8, 8, 23, 32, 33, 37, 40, 40, 40 | 3 | **12/12** |
| `chunk_boundary` | 5 | 2, 3, 5, 9, not in top 40 | 2 | **0/5** |
| `page_boundary` | 1 | 2 | 0 | **0/1** |
| `gold_span_absent` | **0** | — | — | — |

The 18 stage-one items all recover when the contract is supplied; the 6 chunking items never do.
That is the whole finding: the taxonomy is not inferred from the bucket counts alone, the scoped
run tests each bucket's prediction.

The six chunking items, with the best single-chunk coverage of their span:

| item | clause | page | span tokens | best coverage | bucket |
|---|---|---|---|---|---|
| g010 | change_of_control | 1 | 86 | 0.872 | chunk_boundary |
| g016 | change_of_control | 8 | 85 | 0.882 | chunk_boundary |
| g017 | ip_ownership_assignment | 12 | 74 | 0.905 | page_boundary |
| g022 | change_of_control | 21 | 62 | 0.806 | chunk_boundary |
| g023 | ip_ownership_assignment | 14 | 133 | 0.880 | chunk_boundary |
| g024 | non_compete | 19 | 217 | 0.599 | chunk_boundary |

g024's span is 217 tokens, longer than the 160-token window, so no window of this size can ever
contain it; g017 continues over a page break, and windows never cross pages by design. The other
four are cut at a window seam.

### Verification

- Offline suite: `uv run python -m unittest discover -s tests -t .` — 70 tests OK, including the
  new `tests/test_span_diagnosis.py`.
- **The metric and the taxonomy agree item for item.** On the scoped run the runner's own
  `span_rank` field and the taxonomy's recomputation from chunk text give the same 24 hit items
  and the same rank for every item.
- **The window merge is not inventing text.** For all six chunking items the merged page text is a
  substring of the pdfplumber page text, and the full span is present in both — which is what makes
  them chunking failures rather than gold-set failures. The first version of this check joined the
  windows naively, inserted a backwards jump at each seam, and reported all six as absent from the
  document; that wrong result is why `merge_windows` exists.
- **The new unscoped run reproduces the committed baseline exactly** (1/3/40 recall 0.0667 /
  0.1333 / 0.3667, doc_recall@40 0.7667, MRR@40 0.1198), and its `span_recall@40` of 0.2000 equals
  the taxonomy's 6/30. Two independent implementations, one number.

### What this says about the next fix

1. **Stage one, for 18/30 misses.** Six contracts never enter the top 40 and twelve enter so late
   (median rank 32.5 of 40) that no slot is left for the clause. Every one of these 18 is a span
   hit with the contract known, so no chunk-side change can reach them. This is the same
   conclusion the scoped page ablation reached, now shown at span level and with the stage-two
   alternative measured away: chunk ranking inside a contract is not the defect.
2. **Chunking, for 6/30, and it caps the ceiling at 0.8000.** This work is independent of stage one
   and stacks on top of it: a window that crosses page breaks, or a larger window, is the only way
   those six can ever be retrieved. It also matters for answering even when the page is found,
   because `span_coverage@40` 0.5229 unscoped means the context often holds half a clause.
3. **Gold set: no action on this evidence.** Zero `gold_span_absent`. Six spans are longer than a
   window, which is a chunking fact, not a mis-annotated item.

### Unmeasured

- No generation: answer metrics are unchanged and still blocked (D28).
- One k (40), one chunk table (`chunks_clause`, 160/50), one gold set — the taxonomy describes that
  configuration only.
- Whether a different chunking would lift the six is a hypothesis, not a measurement; no window or
  page-crossing variant was built or run.

## 2026-12-03 — Page-crossing windows: ceiling 24/30 → 21/30, span recall 6/30 → 7/30

Run file: `docs/runs/20261203T175913Z-pagecross-span40.json`. Taxonomy:
`docs/runs/20261203T175913Z-pagecross-taxonomy.json`. Retrieval only, no generation, no quota.
D34 set the acceptance rule before this run: adopt page-crossing windows only if the chunking
ceiling and `span_recall@40` both rise (D35).

**Corpus.** Same 50 contracts, same 1,025 pages, same 160-token window and 40-token overlap. The
only change is that windows are cut from the whole document instead of one page, so a window can
carry text from two pages: 1,170 of 4,716 windows (24.8%) do. The 50-word-piece floor is applied per
document. No window exceeds 160 tokens. The corpus is `chunks_pagecross`; the other corpus stays
loaded as `chunks_clause`.

| metric (k=40, unscoped, hybrid, pool 50) | `chunks_clause` (D34) | `chunks_pagecross` | 95% CI (pagecross) |
|---|---|---|---|
| chunking ceiling (`span_in_one_chunk`) | 24/30 = 0.8000 | **21/30 = 0.7000** | — |
| `span_recall@40` | 6/30 = 0.2000 | **7/30 = 0.2333** | [0.1179, 0.4093] |
| `span_mrr@40` | 0.0722 | 0.0843 | — |
| `span_coverage@40` | 0.5229 | 0.5396 | — |
| `span_recall_given_doc@40` | 0.2609 | 0.3889 | [0.2030, 0.6138] |
| `span_recall_given_page@40` | 0.5455 | 0.7778 | [0.4526, 0.9368] |
| page `recall@40` | 0.3667 | 0.3000 | [0.1666, 0.4788] |
| `doc_recall@40` | 0.7667 | 0.6000 | [0.4232, 0.7541] |

**Item-level containment.** Presence of the span in a chunk of the gold contract was recomputed
directly in both tables. Five items change, and the ceiling difference is exactly those five:

| item | span words | `chunks_clause` chunks | `chunks_pagecross` chunks | change |
|---|---|---|---|---|
| g022 | 62 | 0 | 1 | gained |
| g006 | 35 | 1 | 0 | lost |
| g007 | 48 | 1 | 0 | lost |
| g029 | 82 | 1 | 0 | lost |
| g030 | 50 | 1 | 0 | lost |

The four lost spans are longer than the 40-token overlap (about 30 words), so a seam can split
them. The page corpus avoided that split by restarting a window at each page's first word. g017, the
`page_boundary` item, now has its span in the merged document text (`span_in_doc_text` true) but
still not in one window: 74 words, coverage 0.9054. Its page break was not the only cause.

**Taxonomy of the misses (30 items, k=40).** `span_hit` 7, `chunk_boundary` 9, `wrong_contract` 9,
`contract_crowding` 5, `gold_span_absent` 0, `page_boundary` 0 by construction. Stage 1 therefore
accounts for 14 items and window alignment for 9. The seven hits match the runner's own
`span_recall@40` of 7/30.

**Page attribution.** `page` is the page of a window's first word, so a page that starts inside a
window has no hit that can cite it: 64 of 1,025 pages (6.2%), against 1 in the clause corpus. The
count comes from the distinct `(doc_id, page)` pairs in each table (961 of 1,025 for this corpus,
1,024 for the clause corpus), and the corpus file agrees with the table. Page-based `recall@40` on
this corpus undercounts and is not comparable with the clause figure; the drop from 0.3667 to
0.3000 is not evidence about retrieval.

The page-attribution count is the distinct `(doc_id, page)` pairs in the corpus (961 of 1,025), not
a page-loss statistic. The crossing variant was removed from the tree after this measurement (it is
recoverable from commit `b4510d8`); the run files above are the evidence.

## 2026-12-03 — Wider overlap: the chunking ceiling reaches 28/30, page recall does not

Run file: `docs/runs/20261203T184617Z-overlap120-span40.json`. Taxonomy:
`docs/runs/20261203T184617Z-overlap120-taxonomy.json`. Retrieval only, no generation, no quota.
D36 fixed the value rule before the run: a span fits one window when its token length is at most
the overlap, and the four spans cut at 40 tokens are 62 to 86 words, so overlap 120 is the smallest
round value above all four. Window size, floor, retriever, pool and k are unchanged.

**Corpus.** `chunks_clause_ov120`: 12,214 windows (2.6× the 4,657 of `chunks_clause`), 1,921,284
indexed tokens (2.7× 706,120), 0 over the 160-token ceiling, 1 page lost to the 50-word floor. A
query still returns 40 chunks of at most 160 tokens, so the **answer context cost is unchanged**;
only index size, embedding time and index storage grow.

| metric (k=40, unscoped, hybrid, pool 50) | 160/40 | **160/120** | 95% CI (120) |
|---|---|---|---|
| chunking ceiling (`span_in_one_chunk`) | 24/30 = 0.8000 | **28/30 = 0.9333** | — |
| `span_recall@40` | 6/30 = 0.2000 | 9/30 = 0.3000 | [0.1666, 0.4788] |
| `span_mrr@40` | 0.0722 | 0.0996 | — |
| `span_coverage@40` | 0.5229 | 0.5543 | — |
| page `recall@40` | 11/30 = 0.3667 | 9/30 = 0.3000 | [0.1666, 0.4788] |
| `doc_recall@40` | 23/30 = 0.7667 | 19/30 = 0.6333 | [0.4551, 0.7813] |

**Paired comparison against the 160/40 run** (30 paired items, k=40):

| outcome | change | gained | lost | exact McNemar p |
|---|---|---|---|---|
| span hit | 6/30 → 9/30 | g011, g016, g022, g025 | g021 | 0.3750 |
| contract hit | 23/30 → 19/30 | — | — | 0.2888 |
| clause page | 11/30 → 9/30 | — | — | 0.4795 |

No paired difference is significant. Span hits rise by three; both page-level measures fall by
four and two. The ceiling rise is the only result with a mechanical cause rather than a ranking
change.

**Why 28 and not 30.** g023 (133 words) and g024 (217 words) are longer than a 160-token window, so
no window of this size can contain them. The ceiling computed directly from the corpus file before
embedding and again by the taxonomy after the run agree at 28/30.

**Taxonomy (30 items, k=40).** `span_hit` 9, `wrong_contract` 10, `contract_crowding` 9,
`chunk_boundary` 2, `gold_span_absent` 0, `page_boundary` 0. The two chunking items are g023 and
g024, both longer than a window. Stage 1 therefore accounts for 19 of 30 misses: the ceiling moved,
the ranking did not.

**Measurement defect found and fixed.** On the first taxonomy pass g024 read as
`gold_span_absent`. The cause was the page-text merge: `SPAN_OVERLAP_CHARS` was 600, below the
~660-character overlap of a 120-token seam, so the merge left duplicate text and the span could not
be found across the seam. The cap is now 1200 characters. Re-running the clause-corpus taxonomy
after the change reproduces its committed items and summary exactly, so only this run's taxonomy
changed.

**Verification.**

- Offline suite: 71 tests OK after the rejected crossing variant was removed (the nine crossing
  tests went with it).
- Ceiling 28/30 measured twice, before embedding and by the taxonomy.
- Runner and taxonomy agree on the hit count: 9 of 30 in both.
- Both runs are unscoped, hybrid, pool 50, k=40, on gold sha256 `86197ff16ecb7148…`.

**What this says about the next fix.**

1. **Overlap alone does reach 28/30**, so the ceiling was an alignment limit, not a hard cap of the
   window size for the four medium spans.
2. **It does not buy recall.** Three span hits for 2.6× the index and lower page metrics is not a
   trade to adopt without a scoped confirmation.
3. **The next chunking lever is window size** (to reach g023's 133 words) or a cut at clause
   boundaries, judged on page and span metrics together.

**Unmeasured.**

- One overlap value (120) and one window size (160).
- No generation: answer metrics unchanged and still blocked (D28).

## 2026-12-03 — Scoped run on the 120-token corpus: chunking closed at 23/30

Run file: `docs/runs/20261203T185349Z-overlap120-scoped-span40.json`. Taxonomy:
`docs/runs/20261203T185349Z-overlap120-scoped-taxonomy.json`. Same corpus, retriever and k, with
`--scope scoped` so only the gold contract's chunks are searched. This removes stage one from the
measurement and asks one question: does the wider overlap retrieve more clauses when the contract
is known?

| metric (k=40, scoped) | 160/40 | 160/120 |
|---|---|---|
| `span_recall@40` | 24/30 = 0.8000 | 23/30 = 0.7667 |
| `span_mrr@40` | 0.3092 | 0.4388 |
| `span_coverage@40` | 0.9554 | 0.8853 |
| page `recall@40` | 30/30 = 1.0000 | 29/30 = 0.9667 |
| `doc_recall@40` | 1.0000 | 1.0000 |

**Answer: no.** The wider overlap raises the corpus ceiling to 28/30 but retrieves one span fewer
when the contract is known, and the spans it does find rank higher (`span_mrr@40` 0.4388 against
0.3092) while carrying less of the clause on average (coverage 0.9554 to 0.8853). Five spans that
fit one chunk are not in the contract's own top 40 chunks; g023 and g024 remain impossible because
they are longer than a window.

The taxonomy calls those five `contract_crowding`, which is the bucket name written for an
unscoped pool. In a scoped run the condition means the span chunk lost to other chunks of the same
contract, so it is a chunk-ranking result, not a stage-one one.

**Consequence.** The chunking question is settled: the extra ceiling of the 120-token overlap is
not reachable by chunk ranking, so the adopted 160/40 corpus stays. Stage one is now the only open
retrieval lever.

## 2026-12-03 — Stage one: re-weighting the two signals changes nothing

Evidence: `docs/runs/20261203T185930Z-stage1-ranks.json`. Tool:
`services/eval/diagnose_stage1.py`. Stage one ranks all 50 contracts with two signals (mean cosine
of a contract's best 5 chunks, and whole-document `ts_rank`) and fuses them by RRF (D21). The
taxonomy attributes 18 of 30 misses to stage one on the adopted corpus, and 19 of 30 on the
120-token corpus.

| variant | @5 | @10 | @20 | @30 | @40 |
|---|---|---|---|---|---|
| RRF 1:1 (adopted) | 9 | 13 | **19** | 25 | 26 |
| dense only | 3 | 8 | 19 | 25 | 26 |
| lexical only | 6 | 6 | 7 | 8 | 8 |
| RRF 2:1 dense | 9 | 13 | 19 | 24 | 26 |
| RRF 3:1 dense | 7 | 13 | 19 | 25 | 26 |
| RRF 1:2 dense | 8 | 13 | 19 | 25 | 25 |
| best of dense or lexical (oracle) | 9 | 13 | 19 | 26 | 26 |

**Findings.**

1. Every fusion gives 19/30 at a cutoff of 20, and so does the oracle that takes the better of the
   two signals per item. The weights are not the constraint.
2. The lexical signal returns a matching document for only 9 of 30 questions, so RRF is dense-only
   for 21 items by construction. Where it does match, it is decisive near the top: lexical-only puts
   six items in the top 5.
3. The gold contract sits mid-table rather than missing: 19 items in the top 20, 6 in 21 to 30, 1 in
   31 to 40, and 4 at 41 to 50. Median dense rank is 17.
4. Stage one places 26/30 contracts in the top 40 while unscoped chunk retrieval finds 11/30 gold
   pages. Identification is not the last limiter; the fixed 40-chunk budget spread over candidate
   contracts is.

**Decision (D37).** Keep RRF. A new signal, not a new weight, is what stage one needs (contract
metadata such as party names or defined terms, or a document-level text embedding). The stage-two
follow-up is to allocate the chunk budget per candidate contract, which is the D23 drill-down
question with the stage-one ranks now showing why it matters.

**Unmeasured.** No new two-stage `run_eval` run in D37; this entry measures ranking only. Counts
differ by corpus: 18 stage-one misses on the adopted 160/40 corpus, 19 on the 160/120 one.

**Verification.**

- Offline suite: `uv run python -m unittest discover -s tests -t .` — 80 tests OK, including nine
  new tests in `tests/test_chunk_pages.py` for window spanning, page assignment, substring text,
  unique ids and the per-document floor.
- No chunk in `chunks_pagecross` exceeds 160 tokens; 1,170 chunks contain a newline; every chunk
  text is a substring of the joined page text (test) and all hit chunk ids resolve in the table
  (`diagnose_spans` printed no missing-chunk warning).
- Both corpora were scored on the same gold set (sha256 `86197ff16ecb7148…`) with the same
  retriever settings; the containment table above is a direct query, not a re-derivation.
- The ceiling arithmetic closes: 24 − 4 + 1 = 21.

**What this says about the next fix.**

1. **Page breaks were not the main chunking cause.** Removing them fixed one item and broke four.
   The variant is a negative control, not a candidate.
2. **Window alignment dominates.** Nine items fail on a seam, and the four losses are spans longer
   than the overlap. Overlap or window size is the lever; page boundaries are not.
3. **Stage one is still the binding constraint.** 14 of 30 misses are stage-one items, and span
   recall (7/30) sits well below the corpus ceiling (21/30), so most retrievable spans are not in
   the top 40.

**Unmeasured.**

- One window size and one overlap. A larger overlap or a clause-aligned start is untested.
- Unscoped only at k=40; no generation, so answer metrics are unchanged and still blocked (D28).
- Page `recall@k` on the crossing corpus, for the attribution reason above.

## 2026-12-03 — Per-contract chunk quota in stage two: contracts 21 → 26, spans 6 → 4

**Question.** D37 showed that stage one ranks 26 of 30 gold contracts in its top 40, while the
pooled stage two returns a span-bearing chunk for 6 of them. Does a fixed chunk quota per candidate
contract turn that contract coverage into more span hits at the same 40-slot budget?

**Method.** `retrieve_quota` drills every candidate and fills the k slots round-robin: rank 1 of
each contract, then rank 2, and so on, with a cap of Q chunks per contract. `run_eval
--candidate-quota Q` selects the path and needs `--candidate-docs`. Arms: `chunks_clause`, k=40,
hybrid, `--no-generate`, 30 items. Each run took 140 to 160 s on the CPU embedder.

| arm | recall@40 | doc_recall@40 | identified | MRR@40 | span_recall@40 | span_MRR@40 | span_coverage@40 |
|---|---|---|---|---|---|---|---|
| pooled N=20 (current) | **0.4000** | 0.6333 | 19 | 0.1038 | **0.2333** | **0.0511** | **0.5421** |
| quota N=20, Q=2 | 0.3667 | 0.6333 | 19 | 0.0948 | 0.1667 | 0.0274 | 0.5063 |
| pooled N=40, depth 50 | 0.3667 | 0.7000 | 21 | 0.1197 | 0.2000 | 0.0721 | 0.5229 |
| pooled N=40, depth 25 | 0.3667 | 0.7000 | 21 | 0.1198 | 0.2000 | 0.0722 | 0.5229 |
| quota N=40, Q=1, depth 25 | 0.3667 | **0.8667** | **26** | 0.0950 | 0.1333 | 0.0259 | 0.4935 |

**Answer.** No. The quota loses on both requested metrics against the current two-stage run and
against the same-budget pooled run:

1. Against the current run (N=20): `recall@40` 0.4000 → 0.3667, `span_recall@40` 0.2333 → 0.1667.
2. Against pooled N=40 at the same depth: `recall@40` is equal (0.3667) and `span_recall@40` falls
   0.2000 → 0.1333 (6/30 → 4/30).
3. Paired exact McNemar on the 30 shared items finds no significant change: page hits 1 quota-only
   vs 1 pooled-only (p=1.0000), span hits 0 quota-only vs 2 pooled-only (p=0.5000) at N=40; the
   N=20 pair gives page 1 vs 2 (p=1.0000) and span 0 vs 2 (p=0.5000).

**Why contract coverage did not help.** The quota works as designed at the contract level: N=40 with
Q=1 returns a chunk from the gold contract for 26 of 30 items, which is exactly the stage-one
coverage D37 measured (26/30) and 5 more than the pooled rule (21/30). It converts only 4 of those
26 into a span hit. One chunk per contract spends the whole budget on each contract's single best
chunk, and the gold span is not that chunk for 22 of the 26. The pooled rule spends many slots on the
few contracts it ranks highly, so it finds 6 spans from 21 contracts. MRR also falls in every quota
arm (0.1038 → 0.0948; 0.1198 → 0.0950), because the round robin pushes a good chunk down by the
number of contracts that contribute before it.

**Fusion depth.** The N=40 pair uses depth 25, because 40 contracts × 50 rows is 2,000 and pgvector
caps `hnsw.ef_search` at 1,000. Pooled N=40 at depth 50 and at depth 25 give the same 21/30 contracts
and 6/30 spans (MRR 0.1197 vs 0.1198), so depth does not account for the gap. `candidate_dense_ranked`
now raises a named error when the request exceeds the cap.

**Decision (D38).** Do not adopt a uniform per-contract quota. Contract coverage is not the missing
variable; the budget split must use evidence about where the span sits, either by sizing each
contract's share or by ranking chunks with a span-level signal inside each contract.

**Verification.**

- Offline suite: `uv run python -m unittest discover -s tests -t .` — 84 tests OK, including five new
  tests in `tests/test_quota.py` for round-robin order, the per-contract cap, the k stop, an empty
  candidate, and text attachment.
- Run files: `docs/runs/20261203T190959Z-twostage20-pooled.json`,
  `…191415Z-twostage20-q2.json`, `…191619Z-twostage40-pooled.json`,
  `…191911Z-twostage40-pooled-d25.json`, `…192144Z-twostage40-q1-d25.json`. Each records its
  `candidate_quota`, `candidate_docs` and `retrieval_pool`.
- The paired test reads the two run files' `items` arrays by `item_id`; it is an exact two-sided
  binomial on the discordant pairs.

**Unmeasured.**

- One gold set (30 items) and one corpus (`chunks_clause`). A 2-item change is inside noise; the
  paired tests say the difference is not established in either direction.
- No quota between 1 and 2 at N=40, and no score-weighted or chunk-count-weighted share.
- No generation, so answer metrics are unchanged and still blocked (D28).

## 2026-12-03 — Per-contract floor plus pooled fill: same spans at N=20, no fill room at N=40

**Question.** D38's uniform quota reached stage-one contract coverage but spent only one chunk per
contract. Does a hybrid — one guaranteed chunk per candidate contract, then the remaining slots from
the pooled ranking — keep the coverage and recover the spans?

**Method.** `retrieve_floor_then_pool` drills each candidate for its top fused chunk, places those
first in stage-one order, then appends the pooled ordering over the same candidates, skipping
already-taken chunks, until k=40. `run_eval --candidate-floor` selects it. Same corpus and settings
as D38: `chunks_clause`, k=40, hybrid, `--no-generate`, 30 items, depth 50 at N=20 and depth 25 at
N=40 (the pgvector cap, D38).

| arm | recall@40 | identified | MRR@40 | span_recall@40 | span_MRR@40 | span_coverage@40 |
|---|---|---|---|---|---|---|
| pooled N=20 | **0.4000** | 19 | **0.1038** | **0.2333** | **0.0511** | **0.5421** |
| floor + fill N=20 | 0.3667 | 19 | 0.0948 | **0.2333** | 0.0290 | 0.5420 |
| pooled N=40, depth 25 | 0.3667 | 21 | **0.1198** | **0.2000** | **0.0722** | **0.5229** |
| floor + fill N=40, depth 25 | 0.3667 | **26** | 0.0950 | 0.1333 | 0.0259 | 0.4935 |

**Answer.** No. At N=20 the hybrid finds exactly the same seven spans as the pooled arm (zero
discordant items, exact McNemar p=1.0000), loses one page hit (0.4000 → 0.3667, p=1.0000) and drops
both MRR figures (0.1038 → 0.0948; 0.0511 → 0.0290). At N=40 the hybrid cannot exist: 40 candidates
times one guaranteed chunk is the whole 40-slot budget, so the arm is D38's Q=1 quota with zero
discordant items and the same 4/30 spans.

**Why.** The floor is not free and not new information. The guaranteed chunk of each candidate is
already that contract's best chunk under the same fusion, so at N=20 it reorders the pooled result
and spends 20 of the 40 slots on second-tier contracts without adding a span. At N=40 the guarantee
is the entire budget. The rule only has its own shape when the candidate count is between half of k
and k (30 candidates at k=40 is the untested case); outside that band it collapses to the pooled rule
or to the quota.

**Decision (D39).** Do not adopt. Two contract-level budget rules (uniform quota, floor plus fill)
both reach 26/30 contracts at N=40 and both lose spans against the pooled rule, which is evidence
that the span is not a contract's best chunk for most items. The next stage-two change needs a
span-level signal inside a contract, not another contract-level allocation.

**Verification.**

- Offline suite: `uv run python -m unittest discover -s tests -t .` — 88 tests OK, including four new
  tests in `tests/test_quota.py` for floor-first order, no repeated floor chunk, skipping the pooled
  query when the floor fills k, and truncating the floor when k is below the candidate count.
- Run files: `docs/runs/20261203T193012Z-twostage20-floor.json` and
  `…193257Z-twostage40-floor-d25.json`; both record `candidate_floor: true`, `candidate_docs` and
  `retrieval_pool`.
- The N=40 equality with D38's Q=1 arm is checked item by item (0 discordant page or span items),
  not inferred from the aggregate metric.

**Unmeasured.**

- The rule's own regime (30 candidates at k=40) and any N between 20 and 40.
- No generation, so answer metrics are unchanged and still blocked (D28).

## 2026-12-03 — Floor-then-fill in its own regime (N=30, k=40): one span fewer, no page change

**Question.** D39's hybrid was degenerate at N=40 (no fill room) and inert at N=20 (the floor merely
reordered the pooled result). N=30 with k=40 is the only size where 30 guaranteed chunks leave fill
slots. Does the rule win there?

**Method.** `--candidate-docs 30`, k=40, `chunks_clause`, hybrid, `--no-generate`, 30 items, both
arms at `--pool-depth 30` (30 × 30 = 900, inside pgvector's 1000-row `hnsw.ef_search` cap). Pooled
arm via `retrieve(doc_id=candidates)`, floor arm via `retrieve_floor_then_pool`.

| arm | recall@40 | identified | MRR@40 | span_recall@40 | span_MRR@40 | span_coverage@40 |
|---|---|---|---|---|---|---|
| pooled N=30 | **0.3333** | 21 | **0.1193** | **0.1667** | **0.0711** | **0.5083** |
| floor + fill N=30 | **0.3333** | **25** | 0.0942 | 0.1333 | 0.0260 | 0.5029 |

**Answer.** No. Page recall is identical at 10/30 (one discordant page item each way, exact McNemar
p=1.0000). Span recall is one item lower for the floor arm, 5/30 → 4/30, with one discordant item in
pooled's favour (p=1.0000). MRR and span MRR fall (0.1193 → 0.0942; 0.0711 → 0.0260), because 30
guaranteed chunks sit in front of the pooled order.

**What the guarantee does buy, and why it does not help.** `identified@40` rises 21 → 25, which is
exactly stage one's count at 30 candidates (D37: 25/30). Across the three sizes the floor arm matches
stage-one coverage item for item — 19 at N=20, 25 at N=30, 26 at N=40 — while the pooled rule converts
19, 21 and 21 of them. The guarantee is real and complete at the contract level; the gold span is
simply not the contract's best chunk for most items, so a contract-level guarantee cannot recover it,
and it costs rank position on the items the pooled rule already orders well.

Against the current N=20 run the floor N=30 arm is behind on both metrics: page hits 3 pooled-only vs
1 floor-only (p=0.6250), span hits 3 vs 0 (p=0.2500).

**Decision (D40).** Not adopted; D39 stands. The contract-level budget branch is closed: quota (D38)
and floor plus fill (D39, D40) all reach stage-one coverage at N=40 and none improves span recall over
the pooled rule. Stage two needs a span-level score inside a contract.

**Verification.**

- Offline suite: `uv run python -m unittest discover -s tests -t .` — 88 tests OK; no code changed
  this round, so the suite was not re-run after the runs.
- Run files: `docs/runs/20261203T194120Z-twostage30-pooled-d30.json` and
  `…194408Z-twostage30-floor-d30.json`.
- Paired tests read both files' `items` arrays by `item_id` and run an exact two-sided binomial on the
  discordant pairs.

**Unmeasured.**

- One gold set (30 items), so one-item differences are inside noise and the paired tests cannot
  resolve them; the direction of every point estimate still favours pooled.
- No generation, so answer metrics are unchanged and still blocked (D28).

## 2026-12-04 — Lexical magnitude as a span-level stage two (N=20): loses the pages it needs

**Question.** Stage two fuses by RRF rank, which is not comparable across contracts; magnitudes are.
A gold span is verbatim clause text, so ranking the candidate union by `ts_rank` alone is the cheapest
possible span-directed stage two. Does magnitude beat rank?

**Method.** `--candidate-docs 20 --retriever lexical --ks 40 --chunk-table chunks_clause
--no-generate`, 30 items. Stage one is unchanged (hybrid document ranking, 19/30 contracts
identified), so only the stage-two ordering differs from the pooled arm.

| arm | recall@40 | identified | MRR@40 | span_recall@40 | span/given-page | span_coverage@40 |
|---|---|---|---|---|---|---|
| pooled hybrid N=20 | **0.4000** | 19 | **0.1038** | **0.2333** | 0.5833 | **0.5421** |
| lexical stage two N=20 | 0.1667 | 7 | 0.0696 | 0.1333 | **0.8000** | 0.2583 |

**Answer.** No, not as a whole ordering. Pages fall 12/30 → 5/30 — seven items found only by pooled,
none only by lexical, exact McNemar p=0.0156, the only significant paired difference measured in this
stage-two thread. Spans fall 7/30 → 4/30 (4 vs 1, p=0.3750) and `span_coverage@40` halves, 0.5421 →
0.2583.

The mechanism is visible in the coverage column: `ts_rank` magnitudes are not comparable across
contracts, so the 40 slots concentrate on the few contracts that score highest and reach the gold
contract for only 7/30 items.

**What does hold.** Conditional on reaching the page, the lexical order is the better span finder:
`span_recall_given_page@40` 0.8000 (4/5) vs 0.5833 (7/12), and `span_recall_given_doc@40` 0.5714 vs
0.3684. The magnitude therefore carries real span information *inside* a contract and loses it across
contracts. Normalising per contract before the pooled sort would test that directly; it is unmeasured
and no code was written for it.

**Decision (D41).** Not adopted. The pre-registration asked for spans up ≥2 with pages ≥12/30; both
fell.

**Verification.**

- Run file: `docs/runs/20261204T133457Z-twostage20-lex.json`, metrics read from its `metrics` block.
- Paired tests: exact two-sided McNemar on the 30 shared `item_id`s against
  `docs/runs/20261203T190959Z-twostage20-pooled.json`.
- Offline suite: 79 tests OK (`uv run python -m unittest discover -s tests -t .`); this run adds no code.

**Unmeasured.**

- One gold set, 30 items: 5 pages and 4 spans give wide intervals, so only the direction is reliable.
- `ts_rank` is normalised over each chunk here, not over contract text as in D21's stage one, so the
  two lexical scores are not the same quantity.
- No generation, so answer metrics are unchanged and still blocked (D28).

## 2026-12-04 — Per-contract normalised magnitudes as stage two (N=20): coverage repaired, no gain

**Question.** D41's lexical order found the span more often conditional on a page hit (0.8000 vs
0.5833) but spent the budget on the few contracts with the largest `ts_rank`. Normalising each signal
inside its own contract should keep that precision and restore coverage. Does it beat rank fusion?

**Method.** `--candidate-docs 20 --candidate-normalise --ks 40 --chunk-table chunks_clause
--no-generate`, 30 items, stage one unchanged. Stage two drills each candidate 50 chunks deep by dense
and by lexical (50 × 20 = 1000 rows, the `hnsw.ef_search` ceiling), min-max normalises each signal
within the row's own contract, averages the two, and sorts the union pooled; ties break on raw dense,
then raw lexical, then chunk id.

| arm | recall@40 | identified | MRR@40 | span_recall@40 | span/given-page | span_coverage@40 |
|---|---|---|---|---|---|---|
| pooled hybrid N=20 | **0.4000** | 19 | 0.1038 | **0.2333** | 0.5833 | **0.5421** |
| per-contract normalised N=20 | 0.3667 | 19 | **0.1094** | 0.2000 | 0.5455 | 0.5310 |
| lexical magnitude N=20 (D41) | 0.1667 | 7 | 0.0696 | 0.1333 | 0.8000 | 0.2583 |

**Answer.** No. Normalisation does its mechanical job — 5/30 pages and 7/30 contracts become 11/30 and
19/30, seven page items recovered (p=0.0703 against D41) — but against the pooled rule it is a tie
with a slight negative tilt: 12/30 pages → 11/30 and 7/30 spans → 6/30, one item each, both in pooled's
favour (exact McNemar p=1.0000 for both). MRR edges up (0.1038 → 0.1094); `span_coverage@40` edges down
(0.5421 → 0.5310).

D41's conditional advantage does not survive: `span_recall_given_page@40` falls from 0.8000 to 0.5455,
below pooled's 0.5833. That precision came from the unnormalised scale letting a few contracts own the
budget, not from a span signal the rank fusion is missing.

**Why the arms are so close, structurally.** Min-max makes every contract's best chunk 1.0, so the
first 20 slots are exactly one chunk per contract — D39's floor by another route. D39 measured
11/30 pages, 19 identified and 7/30 spans at N=20; D42 measures 11/30, 19 and 6/30. Only the fill
below rank 20 differs, and it changes nothing measurable.

**Decision (D42).** Not adopted; stage two stays the pooled hybrid rule. The stage-two ordering thread
is closed: quota, floor plus fill, lexical magnitude and per-contract normalised magnitude have all
been measured against this baseline and none improves `recall@40` or `span_recall@40`.

**Verification.**

- Run file: `docs/runs/20261204T135407Z-twostage20-normalised.json`, metrics read from its `metrics`
  block; `candidate_normalise: true` and `candidate_docs: 20` in its metadata.
- Paired tests: exact two-sided McNemar on the 30 shared `item_id`s against the pooled
  (`20261203T190959Z`), lexical (`20261204T133457Z`) and pooled-N=30 (`20261203T194120Z`) run files.
- Offline suite: 87 tests OK, including eight new known-answer tests in `tests/test_normalised.py`
  (per-contract vs global normalisation, degenerate contract, missing signal, averaging, tie-breaks,
  `k` truncation, text attachment).

**Unmeasured.**

- One gold set, 30 items: every difference is one item, so the honest reading is a tie, not a loss.
- Only a 0.5/0.5 weighting and min-max were tested; z-scoring per contract, rank-invariant weights or a
  depth other than 50 are unmeasured and untested.
- No generation, so answer metrics are unchanged and still blocked (D28).

## 2026-12-04 — Read-time neighbour-window expansion (D43): three spans for 2.55× context

Pre-registered in **D43**. Stage two and its order are the pooled N=20 rule unchanged; each of the
40 selected slots is read as a passage carrying its neighbours from the same contract in
`(page, chunk_index)` reading order, with the repeated 40-token window overlap removed. Retrieval
only: `--candidate-docs 20 --candidate-neighbours 1 --ks 40 --chunk-table chunks_clause
--no-generate`. No generation, no quota. Runs:
`docs/runs/20261204T163605Z-twostage20-neighbour-merge.json` (corrected merge) and
`docs/runs/20261204T161920Z-twostage20-neighbour.json` (raw concatenation, kept because it exposed a
merge defect).

| metric (30 items) | pooled N=20 | raw concatenation | corrected merge |
|---|---|---|---|
| `recall@40` (page guard) | 0.4000 (12/30) | 0.4000 | **0.4000** |
| `doc_recall@40` | 0.6333 (19/30) | 0.6333 | 0.6333 |
| `identified@40` | 19 | 19 | 19 |
| `span_recall@40` | 0.2333 (7/30) | 0.2667 (8/30) | **0.3333 (10/30)** |
| `span_recall_given_page@40` | 0.5833 | 0.6667 | **0.8333** |
| `span_mrr@40` | 0.0511 | 0.0748 | 0.0879 |
| `span_coverage@40` | 0.5421 | 0.6600 | 0.6511 |
| median passage tokens/item | 6,151 | 18,463.5 (3.00×) | 15,665.5 (2.55×) |

**Paired, same 30 items.** Page hits are identical in both arms (0 discordant items), which is the
guard and is equal by construction: every row keeps its selected chunk's `page`. Span hits: raw
7/30 → 8/30 (gained g011, p=1.0000); corrected merge 7/30 → 10/30 (gained g011, g016, g022, no
losses, exact McNemar p=0.2500). Coverage rises on 23 items and falls on none.

**What happened between the two arms.** The first arm joined the window texts as selected. Adjacent
windows share their boundary text, so every seam read `[tail][tail][continuation]`: g016 and g022
reached `span_coverage` 1.0 under token LCS but still failed `span_rank`'s verbatim containment,
because the duplicated tokens break the contiguous span. Removing the shared suffix/prefix at each
seam (`_merge_texts`) turned both into hits and lowered the passage-token total from 3.00× to 2.55×.
The defective arm is published rather than discarded; no number above depends on it.

**Verdict: the pre-registered rule fails on cost.** Conditions 1-3 hold (page recall exactly 0.4000,
span recall +3 items, coverage up). Condition 4 does not: 15,665.5 token median against a 2.5× cap
of 15,377.5, over by 288 tokens (1.9%). The +3 is also under the 6-item floor this gold set needs
for p<0.05, which D43 recorded before the run. D43 therefore rejects the lever as measured and
leaves the code as an explicit non-default flag.

**What this says.** The chunking misses D34 measured are partly a *read* problem, not only a
chunking problem: with the index untouched, three of the six chunking items now carry the span, and
`span_recall_given_page@40` rises from 0.5833 to 0.8333 while page recall is unchanged. The price is
the whole story: 2.55× the context for three spans in 30. A cheaper read (one-sided neighbour, or
only the seam-adjacent chunk) is unmeasured. There is also a wall-clock cost: the corrected arm took
300.6 s against 179.7 s for the baseline run, most of the extra time being the bge tokenizer count
of 30 × 40 merged passages on CPU.

**Unmeasured.** One gold set, 30 items; no significance at this n. Radius > 1, one-sided expansion,
and merging only across seams (rather than every pair) are untested. No generation, so answer
metrics stay blocked (D28).

## D44 — the K=40 answer arm on a local OpenAI-compatible endpoint (2026-12-06)

The answer step at the adopted K=40 was measured through the D44 adapter, on this machine's own
endpoint, not on Gemini:

```
GENERATOR=openai OPENAI_BASE_URL=http://127.0.0.1:11434/v1 OPENAI_MODEL=clauselens-qwen3b \
  OPENAI_TIMEOUT=600 uv run python -m services.eval.run_eval --mode retrieval \
  --chunk-table chunks_clause --k 40 --limit 20 --tag clause40-answers-openai
```

Settings: Ollama 0.40.21, `clauselens-qwen3b` built from `qwen2.5:3b-instruct` (Q4_K_M, 1.9 GB)
with `num_ctx 16384` and `temperature 0`; hybrid unscoped retrieval, pool 50, no rerank, prompt
`v1`, JSON mode, one attempt per item, cache on. The context size was set deliberately: 40 slots
render 33,744-35,250 characters and the endpoint's OpenAI-compatible path has no `num_ctx` field,
so a default 4096-token context would have truncated the passages while the run still reported
k=40. The run file's median input count is 8,687.5 tokens (range 8,235-8,784), which shows the
whole context reached the model.

| metric (20 gold items) | value | 95 % Wilson |
|---|---|---|
| `answer_coverage` | **20/20 (1.0000)** | [0.839, 1.000] |
| `answer_span_f1` (mean over answered) | **0.2538** | — |
| `answer_span_hit@0.5` | **2/20 (0.1000)** | [0.028, 0.301] |
| `answer_containment` (legacy) | 2/20 (0.1000) | [0.028, 0.301] |
| `answer_citation_correct` (all items) | **4/20 (0.2000)** | [0.081, 0.416] |
| `grounded` (among answered) | **20/20 (1.0000)** | — |
| `cited_retrieved_passage` | 20/20 (1.0000) | — |
| input tokens per answer | median 8,687.5 (8,235-8,784); 172,637 total | — |
| output tokens per answer | median 78 (37-128); 1,634 total | — |
| generation latency | median 8.4 s (6.9-18.6 s) | — |

Wall clock for the 20 items was 121.1 s with 15 cache hits and 5 fresh generations. The hits are
not a caching artefact to hide: the gold set asks **six distinct questions** across its 20 items,
and retrieval is unscoped, so the same question renders the same 40 passages and therefore the
same prompt. The item-level denominators are the ones this project's metric definitions use, so
the rates stand as defined, but the arm holds six distinct generations, no significance is
claimed, and every number is `provider: openai`, model `clauselens-qwen3b`.

**What it says, and what it does not.** Coverage is 1.0, so the answer pipeline can produce a
grounded, passage-citing answer at K=40 on a model that costs nothing to call; citation
correctness (4/20) and span hits (2/20) are low for a 3B model and are that model's, not
Gemini's. Per D44 this is not compared with D24's oracle run: the model and the context differ,
so a difference is not an effect of either. **Gemini at K=40 remains `TODO`**, and D28's paired
oracle comparison was not run.

**Checks run.** Unit suite 94 tests OK after the 429-retry cut and the unreachable-endpoint test
(`tests/test_openai_compatible.py`); the k=4 smoke test and the k=40 probe both returned a
grounded answer before the arm; `run_eval` exit 0. The endpoint was a local Ollama server with
no key, and no network provider was called.
