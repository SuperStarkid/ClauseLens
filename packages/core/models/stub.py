"""Deterministic standing model: verifies the harness without spending quota (D16).

Used by `services.eval.run_eval --stub-answer '<json>'`. It returns the same fixed reply for
every prompt and names itself `stub-v1`, so:

- no API call, no quota, no key;
- its answers land in the cache under a *different* model name than any real generator, so a
  stub entry can never be mistaken for (or served to) a Gemini run.

It implements the same `Model` protocol as the real adapter, which is the point: the path from
gold item to context to prompt to JSON parsing to citation validation is exercised for real.
"""

from __future__ import annotations

from packages.core.models.base import Generation


class StubModel:
    """Returns `reply` verbatim, whatever the prompt."""

    def __init__(self, reply: str, name: str = "stub-v1") -> None:
        self.reply = reply
        self.name = name

    def generate(self, system: str, prompt: str) -> Generation:
        return Generation(text=self.reply, model=self.name, latency_ms=0)
