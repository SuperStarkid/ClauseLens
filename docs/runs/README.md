# Committed eval run files

Byte-for-byte copies of the runs whose numbers appear in `docs/results.md` and
`docs/cost-log.md`, so a fresh clone can trace a published number to the run that produced it.
The runner writes to `services/eval/runs/` (gitignored); a run is copied here when its numbers
are published, and never edited afterwards.

| file | what it is |
|---|---|
| `20261128T192629Z-full.json` | retrieval baseline, 30 gold items, k=8, dense only — the 0.0667 recall@8 |
| `20261128T192646Z-fast.json` | 10-item subset from the same day — a subset, not a second measurement |
| `20261128T195209Z-answers.json` | first run with generation, 30 items: 12 answered, 18 provider failures (10 × 503, 8 × 429) |

Each file carries its own configuration: embed model, generation model and prompt version, k,
gold-set sha256, per-item ranks/citations/answers, metric definitions and the `unmeasured` list.
`docs/results.md` quotes these values and nothing else.

Two schema notes for readers of older files:

- The 2026-11-28 files predate the `mode` field (they are all retrieval mode) and the
  `answer_coverage` metric; `answered: 12` and the per-item flags hold the same information, so
  the rates are re-derivable.
- Stub-model runs (`stub-v1`, used to verify the harness without spending quota) are **not**
  committed. They are harness proofs, cost nothing to regenerate, and their metrics are
  artefacts of a fixed reply — quoting them as answer quality would be wrong (D16).

`docs/results.md` is still the source of truth for what a number *means*; these files are the
evidence for what was measured.

A metric may also be derived from a committed file **without** a new run:
`uv run python -m services.eval.report <file>` reads the per-item ranks and prints contract hit
vs. clause-page recall at each k, per clause, and the items whose contract was found but whose
page was not. That is how the split in `docs/results.md` was produced from
`20261128T192629Z-full.json` — the file was not edited, and no retrieval was re-run.

`uv run python -m services.eval.audit_pages --run <file>` goes one level deeper, still offline and
still without a model call: it re-reads the source PDFs and the stored chunks to check whether a
page miss is a wrongly derived `expected_page` or a clause that continues over a page break. Its
verdicts for this run are in `docs/results.md`; the tool is a diagnostic, not a metric (D18).
