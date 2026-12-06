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

import re
import time

from packages.core import settings
from packages.core.models.base import Generation, MissingKeyError, ModelError

# 503 UNAVAILABLE means the model was busy and the same request may succeed shortly.
TRANSIENT_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 4.0
# A 429 is not always the daily wall: the free tier also caps 5 requests/minute. Retry the
# per-minute one after the delay the provider names; never retry one that says "per day" (D28).
RATE_LIMIT_ATTEMPTS = 3
DEFAULT_RATE_LIMIT_WAIT_SECONDS = 60.0
MAX_TOTAL_ATTEMPTS = 6


def _is_transient(exc: Exception) -> bool:
    """A 503 is worth retrying; a 400/404 is a bug or a bad model id."""
    return "503" in str(exc) or "UNAVAILABLE" in str(exc)


def _is_rate_limit(exc: Exception) -> bool:
    return "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc)


def _is_daily_quota(exc: Exception) -> bool:
    """The free tier's 20/day wall names a per-day description; the 5/minute cap does not."""
    return "per day" in str(exc).lower()


def _retry_after_seconds(exc: Exception) -> float:
    """The provider's own `Please retry in Xs`, or a conservative minute."""
    match = re.search(r"retry in ([0-9.]+)s", str(exc))
    return float(match.group(1)) if match else DEFAULT_RATE_LIMIT_WAIT_SECONDS


class GeminiModel:
    """Thin wrapper over `google-genai`'s `models.generate_content`."""

    provider = "gemini"

    def __init__(
        self,
        model_name: str | None = None,
        api_key: str | None = None,
        max_attempts: int = MAX_TOTAL_ATTEMPTS,
    ) -> None:
        key = (api_key if api_key is not None else settings.gemini_api_key()).strip()
        if not key:
            raise MissingKeyError(
                "GEMINI_API_KEY is not set. Put it in .env (see .env.example) and restart "
                "the API; retrieval keeps working without it, generation does not."
            )
        from google import genai  # imported here so the API starts without the SDK installed

        self.name = model_name or settings.gemini_model()
        # One request is one of the free tier's 20/day, so an eval may need to allow exactly one
        # attempt per item (D28); the API keeps the full retry budget. With no attempt left, a
        # retryable error is raised at once instead of being slept out first.
        self.max_attempts = max(1, max_attempts)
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
        attempts = 0
        transient_retries = 0
        rate_retries = 0
        while attempts < self.max_attempts:
            attempts += 1
            try:
                response = self._client.models.generate_content(
                    model=self.name, contents=prompt, config=config
                )
                break
            except Exception as exc:  # SDK raises a family of errors; all mean "no usable output"
                last_error = exc
                # Nothing left to spend the wait on: sleeping here would sit out the provider's
                # delay and then fail anyway, hiding which error was final. A one-shot call
                # (`max_attempts=1`, the eval's setting) must fail fast and name its cause (D28).
                no_attempt_left = attempts >= self.max_attempts
                if _is_rate_limit(exc):
                    # The daily wall is final; the per-minute cap is not. Retrying a daily 429
                    # only spends the caller's time, retrying a per-minute one is how a
                    # 20-item run gets past a 5/minute cap at all (D28).
                    if (
                        _is_daily_quota(exc)
                        or no_attempt_left
                        or rate_retries >= RATE_LIMIT_ATTEMPTS
                    ):
                        raise ModelError(f"{type(exc).__name__}: {exc}") from exc
                    rate_retries += 1
                    time.sleep(_retry_after_seconds(exc) + 1.0)
                    continue
                if not _is_transient(exc) or no_attempt_left:
                    raise ModelError(f"{type(exc).__name__}: {exc}") from exc
                transient_retries += 1
                if transient_retries >= TRANSIENT_ATTEMPTS:
                    raise ModelError(f"{type(exc).__name__}: {exc}") from exc
                time.sleep(RETRY_BACKOFF_SECONDS * transient_retries)
        if response is None:
            raise ModelError(f"no response after {attempts} attempts: {last_error}")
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
