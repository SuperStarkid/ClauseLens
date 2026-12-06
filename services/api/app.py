"""Step 3: FastAPI `/ask` -- retrieval over the loaded corpus, with doc/page citations.

One code path (D4): the handler calls `packages.core.retrieve.retrieve()`, the same function
the eval runner will call, so a published number describes what the UI actually runs. No
retrieval logic lives in this module -- ranking changes happen in `packages/core/db.py::search`
and are seen here for free.

Generation is wired but **optional at runtime**: with `GEMINI_API_KEY` in `.env` the handler answers
from the retrieved passages and reports which of them it used (`cited_ranks`), so a client can
show exactly the citations the answer rests on. With no key -- or if the provider call fails --
the endpoint still returns 200 with the retrieved citations and an `answer_error` explaining
why there is no answer, because retrieval alone is still useful and a 500 would be misleading.

The database connection is process-pooled (`psycopg_pool`), opened in the lifespan and shared by
`/ask` and `/health`: D29/D30 measured a connection opened per request as 1.7-2.6x the p50 of a
reused one. Set `CLAUSELENS_DB_POOL=0` to fall back to the old per-request path, which the A/B
latency run uses (D31).

Citations are *retrieved*, not independently verified: nothing here checks that a cited page
semantically supports the answer beyond the model having been given only those pages. The eval
measures the two things that can be measured cheaply (D15): answer containment and whether the
model cited the expected page.

Run:
    uv run python -m uvicorn services.api.app:app --host 127.0.0.1 --port 8000 --reload

Try:
    curl -s 127.0.0.1:8000/health
    curl -s -X POST 127.0.0.1:8000/ask -H 'content-type: application/json' \\
         -d '{"question":"what law governs this agreement?","k":3}'

Startup loads bge-small-en-v1.5 (~10 s, CPU) before the port is served, so `retrieval_ms`
measures the query alone rather than a one-off model load.
"""

from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager
from typing import Annotated, Any, AsyncIterator, Iterator

import psycopg
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field, field_validator

from packages.core import db, settings
from packages.core.generate import PROMPT_VERSION, generate_answer
from packages.core.models import get_model
from packages.core.models.base import MissingKeyError, ModelError
from packages.core.retrieve import DEFAULT_K, retrieve, warm

MAX_QUESTION_CHARS = 2000
# D27: the default depth is 40 clause-level chunks (~6.2k passage tokens), and the deepest
# supported request is 60 (~9.2k), so the cap has to admit the ceiling -- a default above the
# cap would make every request fail validation.
MAX_K = 60

# D31: one process-wide pool instead of a connection per request. Small on purpose: Neon's free
# tier caps connections, and the API threadpool can burst above the benchmark's 8 workers.
POOL_ENABLED_ENV = "CLAUSELENS_DB_POOL"
POOL_MIN = 2
POOL_MAX = 10
POOL_TIMEOUT = 30.0


class AskRequest(BaseModel):
    """One question plus how many chunks to cite."""

    question: str = Field(
        ...,
        min_length=3,
        max_length=MAX_QUESTION_CHARS,
        description="Natural-language question about the contracts.",
    )
    k: int = Field(DEFAULT_K, ge=1, le=MAX_K, description="Chunks to retrieve.")

    @field_validator("question")
    @classmethod
    def _collapse_whitespace(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 3:
            raise ValueError("question must contain at least 3 non-space characters")
        return cleaned


class Citation(BaseModel):
    """A retrieved chunk, addressed exactly as a citation needs: doc, page, chunk, text."""

    rank: int
    chunk_id: str
    doc_id: str
    page: int = Field(..., description="1-based PDF page the chunk was cut from.")
    chunk_index: int
    score: float = Field(..., description="RRF fusion score (higher is closer).")
    token_count: int = Field(..., description="bge tokens; always <= 512.")
    text: str = Field(..., description="Verbatim page substring -- what the citation points at.")


class AskResponse(BaseModel):
    question: str
    k: int
    retrieval_ms: int
    generation_ms: int | None = Field(None, description="Provider latency; null when not generated.")
    answer: str | None = Field(None, description="Grounded answer text, or null if generation failed.")
    answer_model: str | None = Field(None, description="Model that produced `answer`, if any.")
    prompt_version: str | None = Field(None, description="Prompt contract version (see D15).")
    cited_ranks: list[int] = Field(
        default_factory=list,
        description="Ranks from `citations` the answer actually used (validated, 1-based).",
    )
    grounded: bool | None = Field(
        None, description="True when the answer cited at least one retrieved passage."
    )
    answer_error: str | None = Field(
        None, description="Why `answer` is null: no key, provider failure, or unusable JSON."
    )
    citations: list[Citation]


def _pool_enabled() -> bool:
    """D31's A/B switch: the default is the pool; 0/false/no keeps the old path."""
    load_dotenv()
    value = (os.environ.get(POOL_ENABLED_ENV) or "1").strip().lower()
    return value not in ("0", "false", "no")


def _build_pool() -> ConnectionPool:
    return ConnectionPool(
        conninfo=db.dsn(),
        min_size=POOL_MIN,
        max_size=POOL_MAX,
        timeout=POOL_TIMEOUT,
        kwargs={"autocommit": True, "connect_timeout": 15},
        name="clauselens-api",
        open=False,
    )


def get_conn(request: Request) -> Iterator[psycopg.Connection]:
    """A pooled connection, or the old per-request one when `CLAUSELENS_DB_POOL=0`."""
    pool = request.app.state.pool
    if pool is not None:
        try:
            with pool.connection() as conn:
                yield conn
        except psycopg.Error as exc:
            raise HTTPException(
                status_code=503, detail=f"database unavailable: {exc}"
            ) from exc
        return
    if request.app.state.pool_error:
        raise HTTPException(
            status_code=503,
            detail=f"database unavailable: {request.app.state.pool_error}",
        )
    try:
        conn = db.connect()
    except SystemExit as exc:  # db.dsn() raises when DATABASE_URL is missing
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"database unavailable: {exc}") from exc
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[psycopg.Connection, Depends(get_conn)]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Load the embedder and open the database pool before serving."""
    warm()
    app.state.pool = None
    app.state.pool_error = None
    if _pool_enabled():
        try:
            pool = _build_pool()
            pool.open(wait=True, timeout=POOL_TIMEOUT)
        except (Exception, SystemExit) as exc:
            # Keep serving without a pool: /ask returns 503 with this reason, as it did when a
            # per-request connect failed, instead of failing the whole process at startup.
            app.state.pool_error = str(exc)
        else:
            app.state.pool = pool
    yield
    if app.state.pool is not None:
        app.state.pool.close()


app = FastAPI(
    title="ClauseLens",
    version="0.1.0",
    description="Hybrid retrieval (dense + Postgres full-text, RRF) over 50 CUAD contracts, returning doc/page citations.",
    lifespan=lifespan,
)


@app.get("/health")
def health(conn: Conn) -> dict[str, Any]:
    """Cheap readiness probe: database reachable, what is loaded, whether answers can be generated."""
    provider = settings.generator()
    generation_model = (
        settings.openai_model()
        if provider == "openai"
        else settings.gemini_model()
        if settings.has_gemini_key()
        else None
    )
    return {
        "status": "ok",
        "chunks": db.count_chunks(conn),
        "embed_model": settings.embed_model(),
        "generation_provider": provider,
        "generation_enabled": bool(generation_model),
        "generation_model": generation_model or None,
        "prompt_version": PROMPT_VERSION,
    }


@app.post("/ask", response_model=AskResponse)
def ask(request: AskRequest, conn: Conn) -> AskResponse:
    """Retrieve the top-k chunks, then answer from them and report which ones were used."""
    started = time.perf_counter()
    try:
        hits = retrieve(request.question, k=request.k, conn=conn)
    except psycopg.Error as exc:  # connection died mid-query, e.g. Neon idle suspend
        raise HTTPException(status_code=503, detail=f"database unavailable: {exc}") from exc
    retrieval_ms = round((time.perf_counter() - started) * 1000)

    answer: str | None = None
    answer_model: str | None = None
    answer_error: str | None = None
    cited_ranks: list[int] = []
    grounded: bool | None = None
    generation_ms: int | None = None

    try:
        model = get_model()
    except MissingKeyError as exc:
        model = None
        answer_error = f"generation unavailable: {exc}"
    if model is None:
        answer_error = answer_error or (
            "generation unavailable: no model is configured. Set GEMINI_API_KEY, or "
            "GENERATOR=openai with OPENAI_BASE_URL and OPENAI_MODEL, in .env and restart the "
            "API; the citations below are retrieved but no answer was generated from them."
        )
    else:
        try:
            generated = generate_answer(request.question, hits, model=model)
        except (MissingKeyError, ModelError) as exc:
            # Retrieval already succeeded, so answer the part we can and say what failed.
            answer_error = f"generation failed: {exc}"
        else:
            answer = generated.text
            answer_model = generated.model
            cited_ranks = generated.cited_ranks
            grounded = generated.grounded
            generation_ms = generated.latency_ms

    return AskResponse(
        question=request.question,
        k=request.k,
        retrieval_ms=retrieval_ms,
        generation_ms=generation_ms,
        answer=answer,
        answer_model=answer_model,
        prompt_version=PROMPT_VERSION if answer is not None else None,
        cited_ranks=cited_ranks,
        grounded=grounded,
        answer_error=answer_error,
        citations=[Citation(rank=rank, **hit) for rank, hit in enumerate(hits, start=1)],
    )
