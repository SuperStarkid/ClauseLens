"""Shared text folding for comparisons (D10).

The PDFs carry stray Unicode (e.g. U+037E where a semicolon belongs) and the two extraction
paths wrap lines differently, so anything that compares contract text -- gold-span location,
answer containment -- must fold first or it reports misses that are extraction artefacts.
Kept in one place so the gold builder and the eval cannot drift apart.
"""

from __future__ import annotations

import re
import unicodedata


def normalise(text: str) -> str:
    """NFKC, drop everything that is not alphanumeric, collapse spaces, lowercase."""
    folded = unicodedata.normalize("NFKC", text)
    folded = re.sub(r"[^0-9A-Za-z]+", " ", folded)
    return re.sub(r"\s+", " ", folded).strip().lower()
