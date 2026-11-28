"""Per-item answer cache, so a rerun never spends provider quota on the same prompt (D16).

The free tier allows 20 generate requests per day, so re-running the eval after changing a
metric, a report or an unrelated file must not cost 30 more calls. A cache entry is keyed by
**everything that determines the answer**: the model name, the prompt version, the system
instruction and the exact prompt text (question + passages + labels). Change the question, the
retrieval result, the system instruction, the prompt or the model and the key changes, so a
stale answer can never be scored as a new one -- including the case where `SYSTEM` is edited
without bumping `PROMPT_VERSION`.

Only successful answers are stored. A 429/503 is a reason to try again later, not a fact about
the item, and caching it would make one bad quota day permanent.

Read and write failures **raise** (`CacheError`) instead of logging and moving on: a cache that
silently fails to write looks identical to a cache that works, and the next run re-spends the
free tier's 20 daily requests. The runner records the failure on the item and in the run file so
it is visible, while still keeping the answers it already paid for.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = REPO / "services" / "eval" / "cache" / "answers"


class CacheError(RuntimeError):
    """The cache exists but could not be read or written. Never swallowed silently."""


def answer_cache_key(prompt: str, model_name: str, prompt_version: str, system: str) -> str:
    """Stable key over model + prompt version + system instruction + exact prompt text."""
    payload = "\x1f".join([model_name, prompt_version, system, prompt])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load(key: str, root: Path | None = None) -> dict[str, Any] | None:
    """Cached answer payload for `key`, or None when there is no entry.

    A missing file is a normal miss. An entry that exists but cannot be read or parsed raises:
    that is a broken cache, and treating it as a miss would quietly re-buy the answer.
    """
    path = (root or DEFAULT_ROOT) / f"{key}.json"
    try:
        body = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise CacheError(f"cannot read cache entry {path}: {exc}") from exc
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise CacheError(f"corrupt cache entry {path}: {exc}") from exc


def store(key: str, payload: dict[str, Any], root: Path | None = None) -> None:
    """Write one answer payload, or raise `CacheError` naming the path that failed."""
    root = root or DEFAULT_ROOT
    path = root / f"{key}.json"
    body = {**payload, "cached_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        root.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise CacheError(f"cannot write cache entry {path}: {exc}") from exc

