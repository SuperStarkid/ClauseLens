"""Exact token counts from the embedding model's own tokenizer.

Why this exists: a chunk window measured in word pieces says nothing about how many
tokens the embedder actually sees. bge-small-en-v1.5 truncates input at
MAX_TOKENS, so a window that is large in tokens silently loses its tail at embedding
time -- the tail stays in the stored text but never influences retrieval.

Only `tokenizers` is needed here (no torch), so this stays importable by ingest.
The tokenizer file (~1 MB) is downloaded from the HF hub on first use; after that
it comes from the local HF cache.
"""

from __future__ import annotations

import os
from functools import lru_cache

from tokenizers import Tokenizer

DEFAULT_MODEL = os.environ.get("EMBED_MODEL", "BAAI/bge-small-en-v1.5")

# bge-small-en-v1.5's max_position_embeddings. Verified against the model's
# config.json rather than recalled from memory; re-check if the model changes.
MAX_TOKENS = 512


@lru_cache(maxsize=2)
def load(model_name: str = DEFAULT_MODEL) -> Tokenizer:
    """Load (and cache) the fast tokenizer for an embedding model."""
    return Tokenizer.from_pretrained(model_name)


def count(text: str, model_name: str = DEFAULT_MODEL) -> int:
    """Token count the embedder would see, including the special tokens it adds."""
    return len(load(model_name).encode(text, add_special_tokens=True).ids)
