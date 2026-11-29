# Triage: hybrid contract misses at k=8

Source run: `services/eval/runs/20261129T050212Z-hybrid.json` (hybrid, k=8, 30 gold items,
`--no-generate`). All numbers below are re-derived from that run plus a fresh retrieval pass
at k=50 (no retrieval code changed). Gold integrity was verified first: every one of the 30
gold spans is located on exactly its recorded `expected_page` in both the PDF and the stored
chunks (see `services/eval/check_gold` and `services/eval/audit_pages`).

## Headline

- Contract hit @8: 8/30. Clause page @8: 6/30. So 22 items never surface their contract in
  the top 8.
- Of those 22, 11 never surface the contract in the top 50 of **either** signal, and 11
  surface it at rank 9-50. The split is the useful diagnostic: the first group cannot be fixed
  by tuning k or fusion weights; the second can.

## Contract-miss split (k=8, 22 items)

| group | count | items | what it means |
|---|---|---|---|
| Never retrieved (doc absent from top-50, both signals) | 11 | g001, g002, g010, g014, g017, g018, g019, g020, g022, g028, g030 | question gives no document-discriminating signal; retriever returns a fixed "prototype" doc per clause type |
| Retrieved but low rank (9-50) | 11 | g004, g006, g007, g009, g011, g012, g013, g016, g021, g023, g029 | contract is in the candidate pool; ranking/fusion, not recall, is the bottleneck |
| Contract hit, page miss | 2 | g003 (p11 expected, p9 returned, "other"), g026 (p31 expected, p32 returned, continuation) | within-document page selection |

## Signal coverage of the 22 contract misses

| signal finds doc (rank <=50) | count | items |
|---|---|---|
| neither dense nor lexical | 7 | g002, g010, g014, g018, g022, g028, g030 |
| dense only | 4 | g001, g006, g012, g020 |
| lexical only | 6 | g004, g011, g013, g016, g017, g021 |
| both (but low rank) | 5 | g007, g009, g019, g023, g029 |

Two observations:

1. The two signals are complementary but neither is strong on its own: lexical-only and
   dense-only sets are disjoint-ish and roughly balanced. A miss in one is often a hit in the
   other, which is why hybrid (8/30) beats both (dense 4/30 contract? lexical 6/30 contract at
   k=8 per the measured runs). But fusion does not always help: g012 is dense rank 5 yet
   hybrid rank 9 (fusion demoted a strong single-signal hit); g004 is lexical rank 6 yet
   hybrid rank 12. RRF with k=60 is smoothing away signal-specific wins.

2. The "never retrieved" 7 items are invisible to both. The questions are templated
   ("What law governs this agreement?", "Can either party terminate this agreement for
   convenience?") and carry no contract-specific tokens, so both the dense embedding and the
   full-text query collapse to a fixed nearest doc per clause type (top-1 for every
   governing_law question is the same document; same for termination). No amount of k or fusion
   tuning fixes that; it needs query/document discrimination (e.g. per-document retrieval,
   document-level first stage, or query expansion).

## Page misses (contract found, page wrong)

- g003 (governing_law, euromedia): expected p11, retrieved p9, audit verdict `other` (2 pages
  off). Gold span is on p11 only. Retrieval returned a different article of the same contract;
  within-document page selection, not a derivation bug.
- g026 (termination_for_convenience): expected p31, retrieved p32, audit verdict
  `continuation`. The clause runs over the page break; page 32 is the continuation. Under the
  exact-page metric this counts as a miss; under the continuation-aware diagnostic it would
  count as a hit (6 exact + 1 continuation = 7/30).

## Gold integrity

All 30 gold spans locate on exactly their recorded `expected_page` in both the PDF and the DB,
and all `doc_id`s are in the manifest. So none of the 22 misses are page-derivation artefacts;
they are retrieval failures. (Verified with `services/eval/check_gold` and `audit_pages`.)

## Not changed

No retrieval code, chunking, or prompts were changed by this triage. Suggested (not
implemented) follow-ups: per-document retrieval / document-first routing for the 7 invisible
items; fusion that preserves single-signal wins (e.g. higher RRF k or max-of-ranks) for the 11
low-rank items; within-document page selection for g003.
