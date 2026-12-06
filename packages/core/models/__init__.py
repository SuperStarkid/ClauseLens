"""Model factory: one cached adapter per process, or None when no key is configured.

Returning None rather than raising keeps retrieval usable without a key: `/ask` degrades to
citations only and says why, instead of returning 500 for a feature it can still serve.

`GENERATOR` picks the adapter (D44): `gemini` (default) or `openai`, meaning any
OpenAI-compatible `/chat/completions` endpoint. A selected provider that is missing its own
configuration raises `MissingKeyError` instead of returning None, so a misconfigured endpoint is
reported rather than silently downgraded to retrieval-only.
"""

from __future__ import annotations

from functools import lru_cache

from packages.core import settings
from packages.core.models.base import MissingKeyError, Model


@lru_cache(maxsize=1)
def get_model() -> Model | None:
    """The configured generator, or None when Gemini is selected and `GEMINI_API_KEY` is empty.

    Cached: the key comes from `.env`, so changing it requires an API restart -- documented
    in the README rather than silently reading the environment on every request.
    """
    provider = settings.generator()
    if provider == "openai":
        from packages.core.models.openai_compatible import OpenAICompatibleModel

        return OpenAICompatibleModel()
    if provider != "gemini":
        raise MissingKeyError(
            f"GENERATOR={provider!r} is not a provider this project has an adapter for; "
            "use 'gemini' or 'openai' (D44)."
        )
    if not settings.has_gemini_key():
        return None
    from packages.core.models.gemini import GeminiModel

    return GeminiModel()
