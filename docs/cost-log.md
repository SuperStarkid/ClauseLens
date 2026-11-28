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

## Adding a row

After any run that spends money or quota, append a section with: date, model + prompt version,
run file path under `docs/runs/`, requests attempted/answered/failed, input/output tokens from
the run file, and the currency cost (tokens × the provider's price, with the price and its source
written down). Keep the failed-call counts visible: a quota wall is a result, not a footnote.
