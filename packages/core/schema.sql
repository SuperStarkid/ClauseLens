-- ClauseLens schema (Step 2b). Idempotent: safe to re-run.
-- Apply with: uv run python -m packages.core.db --init

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id     text    PRIMARY KEY,   -- "<doc_id>:p<page>:c<i>", stable for a given ingest
    doc_id       text    NOT NULL,
    page         integer NOT NULL,      -- 1-based PDF page; citations point here
    chunk_index  integer NOT NULL,
    text         text    NOT NULL,      -- verbatim page substring, never reflowed
    word_pieces  integer NOT NULL,
    token_count  integer NOT NULL,      -- bge tokens incl. [CLS]/[SEP]; always <= 512
    embedding    vector(384) NOT NULL   -- bge-small-en-v1.5, L2-normalised
);

-- Page lookups (eval inspection, "show me the cited page").
CREATE INDEX IF NOT EXISTS chunks_doc_page_idx ON chunks (doc_id, page);

-- Lexical retrieval signal (Postgres full-text) sitting alongside the dense vector index.
-- Used by the hybrid retriever (dense + lexical, fused by RRF) and by the lexical-only
-- ablation. Expression index so it matches `to_tsvector('english', text)` in queries.
CREATE INDEX IF NOT EXISTS chunks_text_fts_idx
    ON chunks USING GIN (to_tsvector('english', text));

-- Approximate nearest neighbour over cosine distance. Safe to create on an empty
-- table; `make embed` truncates and reloads in place.
CREATE INDEX IF NOT EXISTS chunks_embedding_idx
    ON chunks USING hnsw (embedding vector_cosine_ops);

-- Provenance for whatever is loaded right now: embedding model, chunk window,
-- corpus selection hash. Lets an eval number be traced back without local files.
-- Clause-level index (D27): the same columns and indexes, cut into smaller windows and loaded
-- separately, so the page-chunk corpus and every published number built on it stay reproducible.
CREATE TABLE IF NOT EXISTS chunks_clause (LIKE chunks INCLUDING ALL);

-- Page-crossing index (D35): clause-sized windows cut from the whole document, so a window can
-- carry a clause over a page break. `page` is the page of the window's first word.
CREATE TABLE IF NOT EXISTS chunks_pagecross (LIKE chunks INCLUDING ALL);

CREATE TABLE IF NOT EXISTS corpus_meta (
    key   text PRIMARY KEY,
    value jsonb NOT NULL
);
