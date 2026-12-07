"use client";

import { useState } from "react";

/** Mirrors services/api/app.py's response models. Kept local: the UI should fail loudly if
 *  the API contract changes, not silently render undefined. */
type Citation = {
  rank: number;
  chunk_id: string;
  doc_id: string;
  page: number;
  chunk_index: number;
  score: number;
  token_count: number;
  text: string;
};

type AskResponse = {
  question: string;
  k: number;
  retrieval_ms: number;
  generation_ms: number | null;
  answer: string | null;
  answer_model: string | null;
  prompt_version: string | null;
  cited_ranks: number[];
  grounded: boolean | null;
  answer_error: string | null;
  citations: Citation[];
};

const EXAMPLES = [
  "What law governs this agreement?",
  "Can either party terminate this agreement for convenience?",
  "How much notice is required to terminate this agreement?",
];

/** `upjohninc-20200121-10-12g-…` -> `Upjohninc` (the full id stays in the tooltip). */
function shortDoc(docId: string): string {
  const head = docId.split("-")[0] ?? docId;
  return head.charAt(0).toUpperCase() + head.slice(1);
}

function seconds(ms: number | null): string | null {
  if (ms === null) return null;
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/** FastAPI sends `detail: "…"` for HTTPException and `detail: [{ msg }]` for validation. */
function errorMessage(payload: unknown, status: number): string {
  const detail =
    payload && typeof payload === "object"
      ? (payload as { detail?: unknown }).detail
      : undefined;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((entry) =>
        entry && typeof entry === "object" && "msg" in entry
          ? String((entry as { msg: unknown }).msg)
          : String(entry),
      )
      .filter(Boolean);
    if (messages.length > 0) return messages.join("; ");
  }
  return `request failed with HTTP ${status}`;
}

export default function Page() {
  const [question, setQuestion] = useState(EXAMPLES[0]);
  const [k, setK] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<AskResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const cited = new Set(result?.cited_ranks ?? []);
  const generationLabel = result ? seconds(result.generation_ms) : null;

  async function ask(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = question.trim();
    if (trimmed.length < 3 || loading) return;

    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const response = await fetch("/api/ask", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(k ? { question: trimmed, k: Number(k) } : { question: trimmed }),
      });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        setError(errorMessage(payload, response.status));
        return;
      }
      setResult(payload as AskResponse);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setLoading(false);
    }
  }

  return (
    <main>
      <header className="masthead">
        <h1>ClauseLens</h1>
        <p className="tagline">
          Answers over 50 CUAD commercial contracts, with the page each claim comes from.
          Retrieval and generation run in one Python service; this page is a proxy and a view.
        </p>
      </header>

      <form className="ask" onSubmit={ask}>
        <label htmlFor="question">Question</label>
        <div className="row">
          <input
            id="question"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="e.g. what law governs this agreement?"
            maxLength={2000}
            autoComplete="off"
          />
          <select
            aria-label="passages to retrieve"
            value={k}
            onChange={(event) => setK(event.target.value)}
          >
            <option value="">Default</option>
            {[3, 5, 8].map((value) => (
              <option key={value} value={value}>
                top {value}
              </option>
            ))}
          </select>
          <button type="submit" disabled={loading || question.trim().length < 3}>
            {loading ? "Asking…" : "Ask"}
          </button>
        </div>
        <div className="examples">
          {EXAMPLES.map((example) => (
            <button
              key={example}
              type="button"
              className="chip"
              onClick={() => setQuestion(example)}
            >
              {example}
            </button>
          ))}
        </div>
      </form>

      {(loading || error) && (
        <div className="status" role="status" aria-live="polite">
          {loading && <p className="muted">Retrieving passages, then generating an answer…</p>}
          {error && (
            <div className="notice error">
              <strong>Request failed.</strong> {error}
            </div>
          )}
        </div>
      )}

      {result && (
        <section className="result">
          {result.answer ? (
            <article className="answer">
              <div className="answer-head">
                <span className={result.grounded ? "badge ok" : "badge warn"}>
                  {result.grounded ? "grounded" : "no citations"}
                </span>
                <span className="muted">
                  {result.answer_model} · prompt {result.prompt_version}
                  {generationLabel ? ` · ${generationLabel}` : ""}
                </span>
              </div>
              <p>{result.answer}</p>
            </article>
          ) : (
            <div className="notice warn">
              <strong>No answer generated.</strong>{" "}
              {result.answer_error ?? "The response contained neither an answer nor an error."}
              <span className="muted">
                {" "}
                The retrieved passages below are still what the service would answer from.
              </span>
            </div>
          )}

          <div className="cited-pages">
            <h2>Cited pages</h2>
            {result.cited_ranks.length > 0 ? (
              <ul className="chips">
                {result.cited_ranks.map((rank) => {
                  const citation = result.citations[rank - 1];
                  if (!citation) return null;
                  return (
                    <li key={rank}>
                      <a href={`#passage-${rank}`} className="page-chip">
                        <span className="rank">[{rank}]</span> {shortDoc(citation.doc_id)} p
                        {citation.page}
                      </a>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="muted">
                {result.answer
                  ? "The answer cited no retrieved passage."
                  : "No answer, so no pages were cited."}
              </p>
            )}
          </div>

          <h2>
            Retrieved passages <span className="muted small">top {result.k}</span>
          </h2>
          <ol className="passages">
            {result.citations.map((citation) => (
              <li
                key={citation.chunk_id}
                id={`passage-${citation.rank}`}
                className={cited.has(citation.rank) ? "passage cited" : "passage"}
              >
                <div className="passage-head">
                  <span className="rank">[{citation.rank}]</span>
                  <span className="doc" title={citation.doc_id}>
                    {shortDoc(citation.doc_id)}
                  </span>
                  <span className="page">page {citation.page}</span>
                  <span className="muted small">
                    score {citation.score.toFixed(4)} · {citation.token_count} tokens
                  </span>
                  {cited.has(citation.rank) && <span className="badge ok small">cited</span>}
                </div>
                <p className="text">{citation.text}</p>
              </li>
            ))}
          </ol>

          <footer className="timings muted small">
            retrieval {result.retrieval_ms} ms
            {generationLabel ? ` · generation ${generationLabel}` : ""}
          </footer>
        </section>
      )}
    </main>
  );
}
