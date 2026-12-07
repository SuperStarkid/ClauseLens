"""Step 3b: grounded generation -- retrieved chunks in, cited answer out.

Grounding contract (D15):
1. The model sees **only** the retrieved passages, numbered `[1]..[k]`, each labelled with
   the doc id and page it came from. It is told to answer only from them.
2. It replies with JSON: `{"answer": "...", "citations": [<passage numbers>]}`.
3. The cited numbers are validated against the passages that were actually sent: numbers
   outside `1..k` are discarded, duplicates collapsed. `grounded` is true only when at least
   one valid citation survives.
4. Citation objects returned to clients are built from **our retrieval rows**, never from
   model text, so a hallucinated chunk id cannot become a citation.

This module is provider-neutral: it talks to `packages.core.models.base.Model`, and the
Gemini adapter is the only place a vendor SDK is imported (D1). The API and the eval call
`generate_answer()` with the same system prompt and the same `PROMPT_VERSION` (D4), so a
recorded answer-correctness number describes what `/ask` really does.

Usage:
    uv run python -m packages.core.generate "what law governs this agreement?" --k 4
"""

from __future__ import annotations

import argparse
import json
import textwrap
import time
from dataclasses import dataclass, field
from typing import Any

from packages.core import settings
from packages.core.models import get_model
from packages.core.models.base import Generation, Model, ModelError, MissingKeyError

PROMPT_VERSION = "v2"
# ~15k tokens including the passage labels. Sized for the deepest depth anything asks for: the
# API's MAX_K = 60 and `run_eval --k 60`. Measured offline over the 30 gold items' clause hits:
# 40 slots render 33,744-35,250 chars, 60 slots render 50,647-52,244 chars (median 51,445), so a
# cap below the max silently drops trailing passages while the run still reports k hits. 40,000
# delivered 53-55 of 60; 14,000 (the original k=8 constant) delivered 19 of 40 (D28). The cap is
# a safety valve, not a budget: it must not truncate a setting anyone can ask for.
MAX_CONTEXT_CHARS = 56_000

SYSTEM = """You answer questions about commercial contracts using ONLY the numbered passages provided.

Rules:
1. Base every statement on the passages. Do not use outside knowledge about law or about
   these companies.
2. Cite the passage numbers you relied on. Only numbers that appear in the passages are valid.
3. If the passages do not answer the question, say exactly what is missing. Never guess, and
   never present a plausible legal rule as if it came from the contract.
4. Quote the operative wording where it matters, and keep the answer under 120 words.
5. Reply with JSON only, in this shape:
   {"answer": "<answer text>", "citations": [<passage numbers>]}
"""


PAYLOAD_FIELDS = (
    "text",
    "model",
    "prompt_version",
    "cited_ranks",
    "grounded",
    "latency_ms",
    "input_tokens",
    "output_tokens",
)


@dataclass(slots=True)
class Answer:
    """A generated answer plus everything needed to audit or price it."""

    text: str
    model: str
    prompt_version: str
    cited_ranks: list[int]
    grounded: bool
    latency_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    raw: str = field(default="", repr=False)

    def to_payload(self) -> dict[str, Any]:
        """The fields a cache entry needs (`raw` is deliberately dropped)."""
        return {name: getattr(self, name) for name in PAYLOAD_FIELDS}

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "Answer":
        """Rebuild from a cache entry, or raise ValueError naming what is missing."""
        missing = [name for name in PAYLOAD_FIELDS if name not in payload]
        if missing:
            raise ValueError(f"cached answer is missing {', '.join(missing)}")
        return cls(**{name: payload[name] for name in PAYLOAD_FIELDS})


@dataclass(frozen=True, slots=True)
class RenderedPrompt:
    text: str
    passage_count: int


def render_prompt(
    question: str, hits: list[dict[str, Any]], max_chars: int = MAX_CONTEXT_CHARS
) -> RenderedPrompt:
    """Render the retrieved chunks as numbered passages under a size budget.

    Chunk text is verbatim contract text: it is quoted, not paraphrased, so the model can
    copy the operative wording and a reader can check it against the cited page. The default
    budget fit the measured k=60 prompts (D28). The returned count records which ranks made it
    into the prompt if a longer set of passages exhausts the budget.
    """
    lines = [f"Question: {' '.join(question.split())}", "", "Passages:"]
    used = 0
    passage_count = 0
    for rank, hit in enumerate(hits, start=1):
        text = " ".join(hit["text"].split())
        budget = max_chars - used
        if budget <= 0:
            break
        if len(text) > budget:
            text = text[:budget].rstrip() + " ..."
        used += len(text)
        location = hit.get("locator") or f"page={hit['page']}"
        lines.append(f"[{rank}] doc_id={hit['doc_id']} {location} chunk={hit['chunk_index']}")
        lines.append(text)
        lines.append("")
        passage_count = rank
    lines.append("JSON answer:")
    return RenderedPrompt("\n".join(lines), passage_count)


def build_prompt(question: str, hits: list[dict[str, Any]], max_chars: int = MAX_CONTEXT_CHARS) -> str:
    """Return the prompt text for display."""
    return render_prompt(question, hits, max_chars).text


def parse_model_json(raw: str) -> tuple[str, list[int]]:
    """Pull `answer` and `citations` out of the model's reply, or raise `ModelError`.

    Tolerant about wrappers (a stray sentence before the JSON) and about citation types
    (`3`, `"3"`, `3.0`), strict about the two things that matter: there is answer text, and
    the citation field is an array when present.
    """
    start = raw.find("{")
    if start < 0:
        raise ModelError(f"model did not return JSON: {raw[:160]!r}")
    try:
        payload, _ = json.JSONDecoder().raw_decode(raw[start:])
    except json.JSONDecodeError as exc:
        raise ModelError(f"model JSON did not parse: {exc}: {raw[:160]!r}") from exc
    if not isinstance(payload, dict):
        raise ModelError(f"model JSON was {type(payload).__name__}, not an object")

    answer = payload.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        raise ModelError("model JSON had no non-empty 'answer' string")

    citations = payload.get("citations", [])
    if not isinstance(citations, list):
        raise ModelError("model JSON 'citations' must be an array")

    ranks: list[int] = []
    for value in citations:
        if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
            continue
        try:
            ranks.append(int(value))
        except (TypeError, ValueError):
            continue
    return " ".join(answer.split()), ranks


def generate_answer(
    question: str,
    hits: list[dict[str, Any]],
    model: Model | None = None,
    prompt: RenderedPrompt | None = None,
    *,
    extra_instruction: str = "",
) -> Answer:
    """Answer `question` from `hits` alone. Raises MissingKeyError / ModelError.

    `prompt` lets the eval pass the exact prompt it used as its cache key, along with the
    passage count needed to validate citations. It is rendered here when omitted.
    """
    if not hits:
        raise ModelError("no passages were retrieved, so there is nothing to ground an answer in")
    model = model or get_model()
    if model is None:
        raise MissingKeyError(
            "no generation model is configured: set GEMINI_API_KEY, or GENERATOR=openai with "
            "OPENAI_BASE_URL and OPENAI_MODEL (see .env.example), and restart the API."
        )

    rendered = prompt or render_prompt(question, hits)
    if not rendered.passage_count:
        raise ModelError("no passages fit in the generation prompt")

    started = time.perf_counter()
    system = f"{SYSTEM}\n{extra_instruction}" if extra_instruction else SYSTEM
    generation: Generation = model.generate(system, rendered.text)
    text, raw_ranks = parse_model_json(generation.text)
    last_rank = min(rendered.passage_count, len(hits))
    valid_ranks = sorted({rank for rank in raw_ranks if 1 <= rank <= last_rank})

    return Answer(
        text=text,
        model=generation.model,
        prompt_version=PROMPT_VERSION,
        cited_ranks=valid_ranks,
        grounded=bool(valid_ranks),
        latency_ms=generation.latency_ms or round((time.perf_counter() - started) * 1000),
        input_tokens=generation.input_tokens,
        output_tokens=generation.output_tokens,
        raw=generation.text,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grounded answer over retrieved contract chunks")
    parser.add_argument("question", help="natural-language question")
    parser.add_argument("--k", type=int, default=4, help="chunks to retrieve and show the model")
    parser.add_argument("--no-answer", action="store_true", help="print the prompt only, no API call")
    args = parser.parse_args(argv)

    from packages.core.retrieve import retrieve

    hits = retrieve(args.question, k=args.k)
    if args.no_answer:
        print(build_prompt(args.question, hits))
        return 0

    try:
        model = get_model()
    except MissingKeyError as exc:
        print(f"generation unavailable: {exc}")
        return 1
    if model is None:
        print("no generation model is configured: retrieval works, generation cannot run.")
        print(
            "Set GEMINI_API_KEY, or GENERATOR=openai with OPENAI_BASE_URL and OPENAI_MODEL, "
            "in .env (see .env.example) and re-run."
        )
        return 1

    try:
        answer = generate_answer(args.question, hits, model=model)
    except (MissingKeyError, ModelError) as exc:
        print(f"generation failed: {exc}")
        return 1
    print(textwrap.fill(answer.text, 100))
    print(
        f"\nmodel={answer.model} prompt={answer.prompt_version} "
        f"grounded={answer.grounded} latency={answer.latency_ms} ms "
        f"tokens={answer.input_tokens}->{answer.output_tokens}"
    )
    for rank in answer.cited_ranks:
        hit = hits[rank - 1]
        print(f"  [{rank}] {hit['doc_id']} p{hit['page']} score={hit['score']:.4f}")
    if not answer.grounded:
        print("  WARNING: the model cited no valid passage; the answer is ungrounded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
