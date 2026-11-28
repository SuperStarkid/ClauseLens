"""Model factory: one cached adapter per process, or None when no key is configured.

Returning None rather than raising keeps retrieval usable without a key: `/ask` degrades to
citations only and says why, instead of returning 500 for a feature it can still serve.
"""

from __future__ import annotations

from functools import lru_cache

from packages.core import settings
from packages.core.models.base import Model


@lru_cache(maxsize=1)
def get_model() -> Model | None:
    """The configured generator, or None when `GEMINI_API_KEY` is empty.

    Cached: the key comes from `.env`, so changing it requires an API restart -- documented
    in the README rather than silently reading the environment on every request.
    """
    if not settings.has_gemini_key():
        return None
    from packages.core.models.gemini import GeminiModel

    return GeminiModel()
