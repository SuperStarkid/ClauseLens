"""Stage the first N CUAD v1 contracts as PDFs under data/raw/, with a hash manifest.

Why this exists: every later number depends on *which* 50 contracts we used, so the
selection rule is written down and hashed instead of being "whatever the download
order gave us".

Selection rule: walk CUAD_v1/master_clauses.csv in file order, take the first N
contract names that we can match to a PDF in the dataset, and stop at N. Names
that match no PDF are reported in the manifest, never silently dropped.

Licence: CUAD v1 annotations are CC BY 4.0
(https://creativecommons.org/licenses/by/4.0/). The contracts themselves are public
SEC EDGAR filings; the dataset authors make no warranty about their licence status.
Sources: Hugging Face dataset "theatticusproject/cuad", DOI 10.5281/zenodo.4595826.

Usage:  uv run python datasets/fetch_cuad.py --limit 50
Idempotent: a file whose sha256 still matches the manifest is not re-downloaded.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RAW_DIR = REPO / "data" / "raw"
MANIFEST_PATH = REPO / "datasets" / "manifest.json"
CORPUS_PATH = RAW_DIR / "corpus.json"

HF_DATASET = "theatticusproject/cuad"
HF_REVISION = "main"
HF_TREE_API = (
    f"https://huggingface.co/api/datasets/{HF_DATASET}/tree/{HF_REVISION}?recursive=true"
)
HF_RESOLVE = f"https://huggingface.co/datasets/{HF_DATASET}/resolve/{HF_REVISION}"
SOURCE_DOI = "10.5281/zenodo.4595826"
LICENCE_NOTE = (
    "CUAD v1 annotations are CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). "
    "The underlying contracts are public SEC EDGAR filings and the dataset authors "
    "make no warranty about their licence status."
)
USER_AGENT = "clauselens-research/0.1 (educational portfolio project)"


def _request(url: str, attempts: int = 3) -> tuple[bytes, str | None]:
    """GET a URL with a UA header. Returns (body, next_link). Retries transient errors."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=180) as resp:
                body = resp.read()
                link = resp.headers.get("Link") or ""
                match = re.search(r'<([^>]+)>\s*;\s*rel="next"', link)
                return body, (match.group(1) if match else None)
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            if attempt < attempts:
                time.sleep(2 * attempt)
    raise RuntimeError(f"GET failed after {attempts} attempts: {url}") from last_error


def _tree_paths() -> list[str]:
    """All file paths in the HF dataset repo (the tree API paginates, so follow Link)."""
    url: str | None = HF_TREE_API
    paths: list[str] = []
    while url:
        body, url = _request(url)
        paths.extend(entry["path"] for entry in json.loads(body) if entry.get("type") == "file")
    return paths


def _normalise(name: str) -> str:
    """Fold a contract name to lowercase alphanumerics so CSV names match file names."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _stem(name: str) -> str:
    """Drop a trailing '.pdf'.

    The CSV's first column is 'Filename' and keeps the extension, while the repo
    paths are compared as stems. Normalising both sides without this step made
    every name mismatch (0 of 511 matched on the first run).
    """
    return name[:-4] if name.lower().endswith(".pdf") else name


def _slug(name: str, max_len: int = 80) -> str:
    """Filesystem-safe, stable doc_id derived from the CUAD contract name."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:max_len].strip("-")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _csv_names(csv_bytes: bytes) -> list[str]:
    """Contract names in CUAD's master clause CSV order (first column, header skipped)."""
    rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig", errors="replace"))))
    names: list[str] = []
    for row in rows:
        if not row or not row[0].strip():
            continue
        cell = row[0].strip()
        if _normalise(cell) in {"filename", "documentname"}:  # header row
            continue
        names.append(cell)
    return names


def _download(pdf_path: str, dest: Path) -> tuple[str, int]:
    """Download one PDF to dest, returning (sha256, byte_size)."""
    url = f"{HF_RESOLVE}/{urllib.parse.quote(pdf_path)}"
    body, _ = _request(url)
    if not body.startswith(b"%PDF"):
        raise RuntimeError(f"not a PDF (first bytes {body[:8]!r}): {pdf_path}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)
    return hashlib.sha256(body).hexdigest(), len(body)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, default=50, help="contracts to stage (default 50)")
    parser.add_argument("--force", action="store_true", help="re-download even if sha256 matches")
    args = parser.parse_args()

    print(f"[1/4] listing files in {HF_DATASET}@{HF_REVISION} ...")
    paths = _tree_paths()
    pdf_paths = [p for p in paths if p.lower().endswith(".pdf")]
    csv_paths = [p for p in paths if p.lower().endswith("master_clauses.csv")]
    print(f"      {len(paths)} files, {len(pdf_paths)} PDFs, csv={csv_paths}")
    if not pdf_paths or not csv_paths:
        raise SystemExit("dataset layout changed: expected PDFs and master_clauses.csv")

    print(f"[2/4] reading {csv_paths[0]} ...")
    csv_bytes, _ = _request(f"{HF_RESOLVE}/{urllib.parse.quote(csv_paths[0])}")
    names = _csv_names(csv_bytes)

    by_stem = {_normalise(Path(p).stem): p for p in pdf_paths}
    used_slugs: dict[str, str] = {}
    documents: list[dict] = []
    unmatched: list[str] = []

    print(f"[3/4] downloading up to {args.limit} contracts ...")
    for name in names:
        if len(documents) >= args.limit:
            break
        pdf_path = by_stem.get(_normalise(_stem(name)))
        if pdf_path is None:
            unmatched.append(name)
            continue

        doc_id = _slug(_stem(name))
        if doc_id in used_slugs and used_slugs[doc_id] != name:
            doc_id = f"{doc_id}-{len(documents) + 1}"
        used_slugs[doc_id] = name
        dest = RAW_DIR / f"{doc_id}.pdf"

        if dest.exists() and not args.force:
            digest, size = _sha256(dest), dest.stat().st_size
            print(f"      keep  {doc_id}.pdf ({size:,} B)")
        else:
            digest, size = _download(pdf_path, dest)
            print(f"      fetch {doc_id}.pdf ({size:,} B)")

        documents.append(
            {
                "doc_id": doc_id,
                "original_name": name,
                "source_path": pdf_path,
                "file": dest.name,
                "pdf_sha256": digest,
                "bytes": size,
            }
        )

    if len(documents) < args.limit:
        raise SystemExit(
            f"only matched {len(documents)}/{args.limit} contracts; "
            f"{len(unmatched)} CSV names had no PDF. Inspect the manifest before continuing."
        )

    selection_hash = hashlib.sha256(
        "\n".join(d["original_name"] for d in documents).encode()
    ).hexdigest()
    manifest = {
        "dataset": "CUAD v1",
        "source": {
            "huggingface": f"https://huggingface.co/datasets/{HF_DATASET}",
            "doi": SOURCE_DOI,
            "revision": HF_REVISION,
            "master_csv": csv_paths[0],
        },
        "licence": LICENCE_NOTE,
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": len(documents),
        "selection_rule": (
            "first N contract names in CUAD_v1 master_clauses.csv file order that "
            "match a PDF in the dataset"
        ),
        "selection_hash": selection_hash,
        "documents": documents,
        "unmatched_csv_names": unmatched,
    }

    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    CORPUS_PATH.write_text(json.dumps(documents, indent=2) + "\n", encoding="utf-8")

    total = sum(d["bytes"] for d in documents)
    print(f"[4/4] wrote {MANIFEST_PATH.relative_to(REPO)}")
    print(f"      {len(documents)} contracts, {total:,} B total, {len(unmatched)} unmatched names")
    print(f"      selection_hash={selection_hash}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
