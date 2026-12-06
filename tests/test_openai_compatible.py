"""Protocol tests for the OpenAI-compatible adapter, with a faked HTTP transport (D44)."""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

from packages.core.models import get_model
from packages.core.models.base import MissingKeyError, ModelError
from packages.core.models.openai_compatible import OpenAICompatibleModel, Reply

ANSWER = '{"answer":"Delaware law applies.","citations":[1]}'


def reply(payload: dict | str, status: int = 200, headers: dict[str, str] | None = None) -> Reply:
    body = payload.encode("utf-8") if isinstance(payload, str) else json.dumps(payload).encode()
    return Reply(status=status, headers=headers or {}, body=body)


def completion(text: str = ANSWER, **overrides) -> dict:
    payload = {
        "model": "local-1",
        "choices": [{"message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7},
    }
    payload.update(overrides)
    return payload


class FakeTransport:
    """Returns queued replies in order and records every request."""

    def __init__(self, *replies: Reply) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append(
            {"url": url, "headers": dict(headers), "payload": json.loads(body), "timeout": timeout}
        )
        return self.replies.pop(0)


def build(transport, **kwargs) -> OpenAICompatibleModel:
    options = {
        "model_name": "local-1",
        "base_url": "http://127.0.0.1:9/v1",
        "api_key": "",
        "timeout": 5.0,
        "transport": transport,
        "sleep": lambda seconds: None,
    }
    options.update(kwargs)
    return OpenAICompatibleModel(**options)


class RequestShapeTests(unittest.TestCase):
    def test_chat_completions_request_and_response(self):
        transport = FakeTransport(reply(completion()))
        model = build(transport)
        generation = model.generate("system text", "prompt text")

        call = transport.calls[0]
        self.assertEqual(call["url"], "http://127.0.0.1:9/v1/chat/completions")
        self.assertEqual(call["payload"]["model"], "local-1")
        self.assertEqual(
            call["payload"]["messages"],
            [
                {"role": "system", "content": "system text"},
                {"role": "user", "content": "prompt text"},
            ],
        )
        self.assertEqual(call["payload"]["temperature"], 0.0)
        self.assertEqual(call["payload"]["response_format"], {"type": "json_object"})
        self.assertFalse(call["payload"]["stream"])
        self.assertNotIn("Authorization", call["headers"])
        self.assertEqual(generation.text, ANSWER)
        self.assertEqual(generation.model, "local-1")
        self.assertEqual(generation.input_tokens, 11)
        self.assertEqual(generation.output_tokens, 7)

    def test_bearer_token_is_sent_when_configured(self):
        transport = FakeTransport(reply(completion()))
        build(transport, api_key="secret").generate("s", "p")
        self.assertEqual(transport.calls[0]["headers"]["Authorization"], "Bearer secret")

    def test_json_mode_can_be_disabled(self):
        transport = FakeTransport(reply(completion()))
        build(transport, json_mode=False).generate("s", "p")
        self.assertNotIn("response_format", transport.calls[0]["payload"])

    def test_missing_base_url_raises(self):
        with self.assertRaises(MissingKeyError):
            build(FakeTransport(), base_url="")

    def test_missing_model_raises(self):
        with self.assertRaises(MissingKeyError):
            build(FakeTransport(), model_name="  ")


class FailureTests(unittest.TestCase):
    def test_transient_status_is_retried(self):
        transport = FakeTransport(reply({"error": "busy"}, status=503), reply(completion()))
        sleeps: list[float] = []
        model = build(transport, sleep=sleeps.append, max_attempts=3)
        self.assertEqual(model.generate("s", "p").text, ANSWER)
        self.assertEqual(len(transport.calls), 2)
        self.assertEqual(sleeps, [4.0])

    def test_one_shot_call_fails_fast_without_sleeping(self):
        transport = FakeTransport(reply({"error": "busy"}, status=503))
        sleeps: list[float] = []
        model = build(transport, sleep=sleeps.append, max_attempts=1)
        with self.assertRaises(ModelError):
            model.generate("s", "p")
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(sleeps, [])

    def test_rate_limit_is_not_retried(self):
        # D44: local endpoints do not rate-limit; a hosted 429 is recorded, not slept out.
        transport = FakeTransport(reply({"error": "slow down"}, status=429))
        sleeps: list[float] = []
        model = build(transport, sleep=sleeps.append, max_attempts=3)
        with self.assertRaises(ModelError) as caught:
            model.generate("s", "p")
        self.assertIn("429", str(caught.exception))
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(sleeps, [])

    def test_client_error_is_not_retried(self):
        transport = FakeTransport(reply({"error": "model not found"}, status=404))
        model = build(transport, max_attempts=3)
        with self.assertRaises(ModelError) as caught:
            model.generate("s", "p")
        self.assertIn("404", str(caught.exception))
        self.assertIn("model not found", str(caught.exception))
        self.assertEqual(len(transport.calls), 1)

    def test_empty_content_raises(self):
        transport = FakeTransport(reply(completion(text="")))
        with self.assertRaises(ModelError):
            build(transport).generate("s", "p")

    def test_missing_choices_raises(self):
        transport = FakeTransport(reply({"model": "local-1"}))
        with self.assertRaises(ModelError):
            build(transport).generate("s", "p")

    def test_non_json_http_body_raises(self):
        transport = FakeTransport(reply("<html>oops</html>"))
        with self.assertRaises(ModelError):
            build(transport).generate("s", "p")


class TransportErrorTests(unittest.TestCase):
    def test_unreachable_endpoint_raises_model_error_with_url(self):
        import urllib.error

        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("Connection refused")):
            with self.assertRaises(ModelError) as caught:
                build(None).generate("s", "p")
        message = str(caught.exception)
        self.assertIn("cannot reach", message)
        self.assertIn("http://127.0.0.1:9/v1/chat/completions", message)
        self.assertIn("Connection refused", message)


class FactoryTests(unittest.TestCase):
    """`GENERATOR` selects the adapter and the arm's model string is the served one."""

    def tearDown(self) -> None:
        get_model.cache_clear()

    def test_openai_provider_builds_the_adapter(self):
        environment = {
            "GENERATOR": "openai",
            "OPENAI_MODEL": "local-1",
            "OPENAI_BASE_URL": "http://127.0.0.1:9/v1",
        }
        with patch.dict(os.environ, environment, clear=False):
            get_model.cache_clear()
            model = get_model()
        self.assertEqual(model.provider, "openai")
        self.assertEqual(model.name, "local-1")

    def test_unknown_provider_raises(self):
        with patch.dict(os.environ, {"GENERATOR": "bogus"}, clear=False):
            get_model.cache_clear()
            with self.assertRaises(MissingKeyError):
                get_model()


if __name__ == "__main__":
    unittest.main()
