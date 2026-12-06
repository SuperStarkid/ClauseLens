"""Any OpenAI-compatible chat-completions endpoint -- local or hosted (D44).

The second adapter behind `packages.core.models.base.Model`, added so the answer eval is not
hostage to one provider's free-tier daily quota (D28). Ollama's `/v1` API, llama.cpp's server,
LM Studio, vLLM and most hosted APIs accept the same request shape, so one adapter covers a
local model and a paid endpoint. It uses `urllib` from the standard library: no new dependency,
and it works when the `llm` group (and therefore `google-genai`) is not installed.

Selected with `GENERATOR=openai` (`packages/core/models/__init__.py`); Gemini stays the default,
so every committed answer number keeps the path that produced it. The prompt, the JSON contract
and the citation validation are shared with the Gemini arm (`packages/core/generate.py`); only
the transport and the model id differ. `temperature=0` is sent, but a local sampler may not honour
it exactly -- record the model string with any number.

Configuration (D44, `.env.example`): `OPENAI_BASE_URL`, `OPENAI_MODEL`, optional `OPENAI_API_KEY`,
`OPENAI_TIMEOUT`, `OPENAI_JSON_MODE`.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Callable

from packages.core import settings
from packages.core.models.base import Generation, MissingKeyError, ModelError

# 503 UNAVAILABLE / 502 / 504 mean the server was busy or restarting; the same request may work.
# A 429 is not retried: the endpoints this adapter targets (local Ollama, llama.cpp, LM Studio,
# vLLM) do not rate-limit, and a hosted endpoint's quota is its own policy -- retrying it would
# spend the caller's time on a wall the run should record (D44).
TRANSIENT_STATUSES = (502, 503, 504)
TRANSIENT_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 4.0
MAX_TOTAL_ATTEMPTS = 6


@dataclass(slots=True)
class Reply:
    """One HTTP response, reduced to what the adapter needs (so a test can fake it)."""

    status: int
    headers: dict[str, str]
    body: bytes


def _post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> Reply:
    """POST `body` and return the reply, including an HTTP error body rather than raising it."""
    import urllib.error
    import urllib.request

    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return Reply(response.status, dict(response.headers), response.read())
    except urllib.error.HTTPError as exc:
        # 429/503 bodies carry the provider's own explanation; keep them for the error message.
        return Reply(exc.code, dict(exc.headers or {}), exc.read())
    except urllib.error.URLError as exc:
        raise ModelError(f"cannot reach {url}: {exc.reason}") from exc


class OpenAICompatibleModel:
    """`/chat/completions` over HTTP: system instruction plus one user prompt, JSON reply."""

    provider = "openai"

    def __init__(
        self,
        model_name: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float | None = None,
        json_mode: bool | None = None,
        max_attempts: int = MAX_TOTAL_ATTEMPTS,
        transport: Callable[[str, dict[str, str], bytes, float], Reply] | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.base_url = (base_url if base_url is not None else settings.openai_base_url()).rstrip("/")
        if not self.base_url:
            raise MissingKeyError(
                "OPENAI_BASE_URL is empty and GENERATOR=openai. Set it to the endpoint's base "
                "URL (for Ollama: http://127.0.0.1:11434/v1) in .env and restart."
            )
        self.name = (model_name if model_name is not None else settings.openai_model()).strip()
        if not self.name:
            raise MissingKeyError(
                "OPENAI_MODEL is empty and GENERATOR=openai. Set it to the model id the endpoint "
                "serves (e.g. the name `ollama list` prints) in .env and restart."
            )
        self.timeout = timeout if timeout is not None else settings.openai_timeout_seconds()
        self.json_mode = settings.openai_json_mode() if json_mode is None else json_mode
        self.api_key = api_key if api_key is not None else settings.openai_api_key()
        # One request is one item's answer, so an eval sets one attempt per call (D28); a zero
        # budget would otherwise turn the loop into a silent pass.
        self.max_attempts = max(1, max_attempts)
        self._transport = transport or _post
        self._sleep = sleep or time.sleep

    def _payload(self, system: str, prompt: str) -> dict[str, object]:
        payload: dict[str, object] = {
            "model": self.name,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.0,
            "stream": False,
        }
        if self.json_mode:
            # Every supported server that accepts this returns a JSON object; the prompt asks
            # for the same shape, so a server that rejects the field still has instructions.
            payload["response_format"] = {"type": "json_object"}
        return payload

    def generate(self, system: str, prompt: str) -> Generation:
        url = f"{self.base_url}/chat/completions"
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = json.dumps(self._payload(system, prompt)).encode("utf-8")

        started = time.perf_counter()
        attempts = 0
        transient_retries = 0
        while attempts < self.max_attempts:
            attempts += 1
            reply = self._transport(url, headers, body, self.timeout)
            if reply.status == 200:
                break
            detail = reply.body.decode("utf-8", errors="replace")[:400]
            no_attempt_left = attempts >= self.max_attempts
            if reply.status in TRANSIENT_STATUSES and not no_attempt_left:
                transient_retries += 1
                if transient_retries < TRANSIENT_ATTEMPTS:
                    self._sleep(RETRY_BACKOFF_SECONDS * transient_retries)
                    continue
            raise ModelError(f"HTTP {reply.status} from {self.name}: {detail}")
        else:  # pragma: no cover - the loop only ends by break or raise
            raise ModelError(f"no response from {self.name} after {attempts} attempts")
        latency_ms = round((time.perf_counter() - started) * 1000)

        try:
            payload = json.loads(reply.body)
        except json.JSONDecodeError as exc:
            raise ModelError(f"{self.name} returned non-JSON HTTP body: {reply.body[:160]!r}") from exc
        choices = payload.get("choices") if isinstance(payload, dict) else None
        if not isinstance(choices, list) or not choices:
            raise ModelError(f"{self.name} reply had no 'choices': {reply.body[:160]!r}")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        text = message.get("content") if isinstance(message, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise ModelError(
                f"{self.name} returned an empty response (the server may not support this model)"
            )

        usage = payload.get("usage") or {}
        return Generation(
            text=text.strip(),
            model=str(payload.get("model") or self.name),
            latency_ms=latency_ms,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
        )
