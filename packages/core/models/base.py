"""Provider-neutral contract for the generator, so swapping models is one file (D1).

`generate.py` never imports a vendor SDK: it talks to this interface. A test or an offline
run can pass any object with a matching `generate()`, which is how the prompt, the JSON
parsing and the citation grounding are verified without spending API credits.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class MissingKeyError(RuntimeError):
    """No API key is configured, so no request can be made."""


class ModelError(RuntimeError):
    """The provider was reached but the call or its output was unusable."""


@dataclass(slots=True)
class Generation:
    """One raw model completion, before any prompt-specific parsing."""

    text: str
    model: str
    latency_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None


class Model(Protocol):
    """Anything that can turn (system instruction, prompt) into text."""

    name: str

    def generate(self, system: str, prompt: str) -> Generation: ...
