"""Google Gemini adapter -- the only file that imports the vendor SDK (D1).

Structured output matters here because the answer format is JSON-with-citations, so the
request sets `response_mime_type="application/json"` and `temperature=0`. Even so, the
response is parsed defensively in `packages/core/generate.py`: a provider can return valid
JSON that is not the shape asked for, and that must surface as a clear error rather than a
half-empty answer.

The client is created once per process (`packages/core/models/__init__.py` caches it), so a
request does not pay TLS setup every time.
"""

from __future__ import annotations

import time

from packages.core import settings
from packages.core.models.base import Generation, MissingKeyError, ModelError

# 503 UNAVAILABLE means the model was busy and the same request may succeed shortly.
RETRY_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 4.0


def _is_transient(exc: Exception) -> bool:
    """Only a 503 is worth retrying; a 429 is a quota and a 400/404 is a bug or a bad model id."""
    return "503" in str(exc) or "UNAVAILABLE" in str(exc)


class GeminiModel:
    """Thin wrapper over `google-genai`'s `models.generate_content`."""

    def __init__(self, model_name: str | None = None, api_key: str | None = None) -> None:
        key = (api_key if api_key is not None else settings.gemini_api_key()).strip()
        if not key:
            raise MissingKeyError(
                "GEMINI_API_KEY is not set. Put it in .env (see .env.example) and restart "
                "the API; retrieval keeps working without it, generation does not."
            )
        from google import genai  # imported here so the API starts without the SDK installed

        self.name = model_name or settings.gemini_model()
        self._client = genai.Client(api_key=key)

    def generate(self, system: str, prompt: str) -> Generation:
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=0.0,
            response_mime_type="application/json",
        )
        started = time.perf_counter()
        response = None
        last_error: Exception | None = None
        for attempt in range(1, RETRY_ATTEMPTS + 1):
            try:
                response = self._client.models.generate_content(
                    model=self.name, contents=prompt, config=config
                )
                break
            except Exception as exc:  # SDK raises a family of errors; all mean "no usable output"
                last_error = exc
                if not _is_transient(exc) or attempt == RETRY_ATTEMPTS:
                    # 429 on the free tier is a *daily* quota (measured 2026-11-28: 20
                    # requests/day), so retrying it only wastes the caller's time.
                    raise ModelError(f"{type(exc).__name__}: {exc}") from exc
                time.sleep(RETRY_BACKOFF_SECONDS * attempt)
        if response is None:
            raise ModelError(f"no response after {RETRY_ATTEMPTS} attempts: {last_error}")
        latency_ms = round((time.perf_counter() - started) * 1000)

        text = (getattr(response, "text", None) or "").strip()
        if not text:
            raise ModelError("model returned an empty response (possibly blocked by safety filters)")

        usage = getattr(response, "usage_metadata", None)
        return Generation(
            text=text,
            model=self.name,
            latency_ms=latency_ms,
            input_tokens=getattr(usage, "prompt_token_count", None),
            output_tokens=getattr(usage, "candidates_token_count", None),
        )
