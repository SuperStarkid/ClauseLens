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
