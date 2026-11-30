# Cost log

Every provider call this project makes, what it cost, and the limits actually observed. A number
here comes from a recorded run file or from the provider's own response body — never from memory
or a pricing page guess. Unmeasured values are `TODO`.

Provider: Google Gemini (`packages/core/models/gemini.py`, D1). Embeddings are local
(`BAAI/bge-small-en-v1.5`, CPU) and cost nothing per request, so they are not logged here.

## Measured limits

| date | model | tier | limit | source |
|---|---|---|---|---|
| 2026-11-28 | `gemini-3.8-flash` | Free | **20 generate requests / day** | the API's own 429 body: `generate_content_free_tier_requests, limit: 20, model: gemini-3.8-flash, description: Generate content requests per day limit exceeded on Free Tier … Please retry in 12h8m18.701s` |
| 2026-11-30 | `gemini-3.8-flash` | Free | **5 generate requests / minute** | the API's own 429 body: `generate_content_free_tier_requests, limit: 5, model: gemini-3.8-flash, description: Generate content requests per minute limit exceeded on Free Tier … Please retry in 49.113793665s` |

Consequences, stated because they shape the eval:

- A 30-item answer eval does **not** fit in one day on this tier. Use `--limit 10`, enable
  billing, or split across days and say so in the run file.
- The daily cap counts requests, not tokens, so a retried or failed call still spends from it.
  The answer cache (D16) exists so rerunning a report costs nothing.
- `gemini-2.5-flash` is **retired for new keys**: it returned `404 NOT_FOUND` and named
  `gemini-3.8-flash` as the replacement (D1). Requests to it fail without producing a cost.

`TODO`: requests-per-minute behaviour, paid-tier prices per 1M input/output tokens, and whether
a paid tier has a different daily cap. None of these have been observed because billing was
never enabled.

## 2026-11-28 — first answer run (partial, quota-limited)

Run file: [`docs/runs/20261128T195209Z-answers.json`](runs/20261128T195209Z-answers.json)
(model `gemini-3.8-flash`, prompt `v1`, 30 gold items, k=8).

| field | value |
|---|---|
| requests attempted | 30 |
| answered | 12 (40 %) |
| failed | 18 — 10 × `503 UNAVAILABLE`, 8 × `429` daily quota |
| input tokens | **42,288** (the 12 answers recorded by the adapter, summed in the run file) |
| output tokens | **1,803** |
| tokens per answered item | ≈ 3,524 in / 150 out (derived: totals ÷ 12) |
| generation latency | median 64.4 s, range 7.3–117.6 s (wall clock, not billed) |
| currency cost | **$0.00** — free tier, no billing enabled |

Before the eval ran, 3 more requests were spent on verification: one failed `404` against
`gemini-2.5-flash`, one CLI answer, one live `/ask`. That is the whole day's usage: the tier's 20
requests were consumed by setup plus the first 18 items of the run, after which the API refused
with `429` for the rest of the day.

## 2026-11-29 — oracle (generation-only) run, second day of the 20/day cap

Run files: [`docs/runs/20261129T133715Z-oracle20.json`](runs/20261129T133715Z-oracle20.json)
(the live attempt) and [`docs/runs/20261129T134037Z-oracle20.json`](runs/20261129T134037Z-oracle20.json)
(a cache replay, 0 provider calls). Model `gemini-3.8-flash`, prompt `v1`, `--mode oracle`,
20 gold items (the first 20), no retrieval.

| field | value |
|---|---|
| requests attempted | 20 |
| answered | 13 (65 %) |
| failed | 7 — 2 × `503 UNAVAILABLE`, then 5 × `429` daily quota |
| input tokens | **14,015** over the 13 answers (run-level total in the replay file) |
| output tokens | **1,083** |
| tokens per answered item | ≈ 1,078 in / 83 out |
| generation latency | median 183.3 s (wall clock, not billed) |
| wall clock | 999.5 s for the live attempt; 14.9 s for the cache replay |
| currency cost | **$0.00** — free tier, no billing enabled |

The day's allowance went entirely to this measurement: 13 calls that produced answers (one was a
single-item probe, seven came from an attempt that died on a dropped database connection) plus the
seven failed attempts. The `429` wall arrived after the 13th answer, consistent with the 20/day
cap, and it is why a 30-item oracle run still needs billing or a second day: 13 answers is what
one day buys.

Note on token counts: the 2026-11-28 row (42,288 in / 1,803 out over 12 answers) counts the retried
and streamed attempts the adapter made, so it is not directly comparable to the per-answer totals
here (≈ 1,078 in / 83 out). Oracle prompts are one page of text, which is smaller than eight
retrieved chunks plus the earlier run's retry overhead; the two rows record different things and
neither is a price.

## 2026-11-30 — cross-encoder rerank run (local compute, $0.00)

Run file: [`docs/runs/20261130T080622Z-rerank20.json`](runs/20261130T080622Z-rerank20.json)
(`BAAI/bge-reranker-base`, 30 gold items, 50-candidate pool per item, no generation, D25).

| field | value |
|---|---|
| provider requests | **0** — no API call, no quota spent |
| model | `BAAI/bge-reranker-base`, local, CPU (downloaded once, ~1 GB, into the HF cache) |
| pairs scored | 30 items × 50 candidates = 1,500 |
| latency | median **18,546.8 ms per query** for the rerank step alone; 710.0 s wall for 30 items |
| currency cost | **$0.00** — local compute only |

The latency is the cost that matters here: the pre-registered adoption rule allowed 1,500 ms per
query, and this hardware/model pairing is ~12× over it, which is why the reranker was rejected on
cost as well as accuracy. A GPU or a smaller cross-encoder would produce different numbers and
would need its own run.

## 2026-11-30 — two attempts at the clause-default answer run (0 answers, quota spent)

Run files: [`docs/runs/20261130T123335Z-clause40-answers.json`](runs/20261130T123335Z-clause40-answers.json)
(attempt 1) and [`docs/runs/20261130T123759Z-clause40-answers.json`](runs/20261130T123759Z-clause40-answers.json)
(attempt 2). Model `gemini-3.8-flash`, prompt `v1`, retrieval mode, `chunks_clause`, k=40, the first
20 gold items (D28).

| field | attempt 1 | attempt 2 |
|---|---|---|
| generation calls | 34 (7 items × 3 + 13 items × 1) | 20 |
| answered | **0** | **0** |
| failed | 7 × `503 UNAVAILABLE` (3 calls each), then 13 × 429 | 20 × 429 daily |
| input / output tokens | 0 / 0 | 0 / 0 |
| generation latency | none (no answer) | none (no answer) |
| wall clock | 643.4 s | 66.1 s |
| currency cost | **$0.00** | **$0.00** |

The first attempt's 34 calls spent the whole 20/day allowance before an answer was written; the
second met the daily wall on every item (`retry in 19h22m`). This is the measured cost of a
retrying adapter on a request-counted quota, and it is why the eval now allows one attempt per
item. No tokens were billed because no completion was returned.

## Adding a row

After any run that spends money or quota, append a section with: date, model + prompt version,
run file path under `docs/runs/`, requests attempted/answered/failed, input/output tokens from
the run file, and the currency cost (tokens × the provider's price, with the price and its source
written down). Keep the failed-call counts visible: a quota wall is a result, not a footnote.
