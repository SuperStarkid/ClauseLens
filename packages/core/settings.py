"""Env-driven settings shared by the embedder, the retriever and the API.

Read from `.env` (gitignored) or the real environment. Nothing here has a secret
default: a missing secret raises, a missing model name falls back to the model this
project was built against.
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

DEFAULT_EMBED_MODEL = "BAAI/bge-small-en-v1.5"
# Retired for new API keys on 2026-11-28: the API answered 404 and named this replacement.
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
# D44: which adapter answers. Gemini stays the default so every committed answer number keeps
# the path that produced it; "openai" selects any OpenAI-compatible endpoint.
DEFAULT_GENERATOR = "gemini"
# Ollama's documented OpenAI-compatible base, so a local endpoint needs only OPENAI_MODEL.
DEFAULT_OPENAI_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_OPENAI_TIMEOUT_SECONDS = 180.0


def embed_model() -> str:
    """Embedding model id. Must match the vectors already in the database."""
    load_dotenv()
    return (os.environ.get("EMBED_MODEL") or DEFAULT_EMBED_MODEL).strip()


def gemini_model() -> str:
    load_dotenv()
    return (os.environ.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip()


def gemini_api_key() -> str:
    """The API key, or "" when unset. Never logged and never returned in a response body."""
    load_dotenv()
    return (os.environ.get("GEMINI_API_KEY") or "").strip()


def has_gemini_key() -> bool:
    return bool(gemini_api_key())


def generator() -> str:
    """Which generation adapter to build: "gemini" (default) or "openai" (D44)."""
    load_dotenv()
    return (os.environ.get("GENERATOR") or DEFAULT_GENERATOR).strip().lower()


def openai_base_url() -> str:
    """Base URL of the OpenAI-compatible endpoint, without a trailing slash."""
    load_dotenv()
    value = (os.environ.get("OPENAI_BASE_URL") or DEFAULT_OPENAI_BASE_URL).strip()
    return value.rstrip("/")


def openai_model() -> str:
    """Model id as the endpoint names it; empty when unset (no default is invented)."""
    load_dotenv()
    return (os.environ.get("OPENAI_MODEL") or "").strip()


def openai_api_key() -> str:
    """Optional bearer token: local servers usually need none, hosted endpoints do."""
    load_dotenv()
    return (os.environ.get("OPENAI_API_KEY") or "").strip()


def openai_timeout_seconds() -> float:
    """Per-call HTTP timeout. A 10k-token local prompt can take minutes on CPU."""
    load_dotenv()
    raw = (os.environ.get("OPENAI_TIMEOUT") or "").strip()
    try:
        value = float(raw) if raw else DEFAULT_OPENAI_TIMEOUT_SECONDS
    except ValueError:
        return DEFAULT_OPENAI_TIMEOUT_SECONDS
    return value if value > 0 else DEFAULT_OPENAI_TIMEOUT_SECONDS


def openai_json_mode() -> bool:
    """Whether to send `response_format={"type":"json_object"}`; some servers reject it."""
    load_dotenv()
    raw = (os.environ.get("OPENAI_JSON_MODE") or "1").strip().lower()
    return raw not in ("0", "false", "off", "no")
