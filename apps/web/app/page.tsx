"use client";

import { Badge } from "@astryxdesign/core/Badge";
import { Button } from "@astryxdesign/core/Button";
import { TextArea } from "@astryxdesign/core/TextArea";
import { useEffect, useState } from "react";

/** Mirrors services/api/app.py's response models. Kept local: the UI should fail loudly if
 *  the API contract changes, not silently render undefined. */
type Citation = {
  rank: number;
  chunk_id: string;
  doc_id: string;
  page: number;
  locator?: string | null;
  chunk_index: number;
  score: number;
  token_count: number | null;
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
const UPLOADS = process.env.NEXT_PUBLIC_CLAUSELENS_UPLOADS === "1";
const WORKSPACE_EXAMPLES = [
  "Summarize the key points",
  "What dates or deadlines are listed?",
];

type WorkspaceDocument = { id: string; name: string; pages: number };

function documentType(file: File) {
  const extension = file.name.split(".").pop()?.toLowerCase();
  if (extension === "pdf") return "application/pdf";
  if (extension === "docx")
    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
  if (extension === "txt") return "text/plain";
  throw new Error("Choose a PDF, Word (.docx), or plain text (.txt) file.");
}

/** `upjohninc-20200121-10-12g-…` -> `Upjohninc` (the full id stays in the tooltip). */
function shortDoc(docId: string): string {
  const head = docId.split("-")[0] ?? docId;
  return head.charAt(0).toUpperCase() + head.slice(1);
}

function documentExtent(document: WorkspaceDocument): string {
  const name = document.name.toLowerCase();
  const unit = name.endsWith(".pdf")
    ? "page"
    : name.endsWith(".txt")
      ? "line"
      : "paragraph";
  return `${document.pages} ${unit}${document.pages === 1 ? "" : "s"}`;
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
  const [question, setQuestion] = useState(UPLOADS ? "" : EXAMPLES[0]);
  const [k, setK] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<AskResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [documents, setDocuments] = useState<WorkspaceDocument[] | null>(null);
  const [selected, setSelected] = useState("");
  const [uploading, setUploading] = useState(false);
  const [documentError, setDocumentError] = useState<string | null>(null);
  const [fillStatus, setFillStatus] = useState("");

  const cited = new Set(result?.cited_ranks ?? []);
  const generationLabel = result ? seconds(result.generation_ms) : null;

  useEffect(() => {
    if (!UPLOADS) return;
    const controller = new AbortController();
    async function loadDocuments() {
      try {
        const response = await fetch("/api/documents", {
          signal: controller.signal,
        });
        const payload = await response.json();
        if (!response.ok)
          throw new Error(errorMessage(payload, response.status));
        setDocuments(payload as WorkspaceDocument[]);
      } catch (cause) {
        if (!controller.signal.aborted) setDocumentError(String(cause));
      }
    }
    void loadDocuments();
    return () => controller.abort();
  }, []);

  async function upload(file: File) {
    setUploading(true);
    setDocumentError(null);
    try {
      if (file.size > 10 * 1024 * 1024)
        throw new Error("Files may be up to 10 MB.");
      const response = await fetch(
        "/api/documents?" + new URLSearchParams({ name: file.name }),
        {
          method: "POST",
          headers: { "content-type": documentType(file) },
          body: file,
        },
      );
      const payload = await response.json();
      if (!response.ok) throw new Error(errorMessage(payload, response.status));
      const doc = payload as WorkspaceDocument;
      setDocuments((current) => [doc, ...(current ?? [])]);
      setSelected(doc.id);
      setResult(null);
    } catch (cause) {
      setDocumentError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setUploading(false);
    }
  }

  async function fill(file: File) {
    setUploading(true);
    setDocumentError(null);
    setFillStatus("Finding evidence and filling your template…");
    try {
      if (file.size > 10 * 1024 * 1024)
        throw new Error("Templates may be up to 10 MB.");
      const params = new URLSearchParams({ name: file.name });
      if (selected) params.set("document_id", selected);
      const response = await fetch("/api/documents/fill?" + params, {
        method: "POST",
        headers: { "content-type": documentType(file) },
        body: file,
      });
      if (!response.ok)
        throw new Error(errorMessage(await response.json(), response.status));
      const href = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = href;
      link.download = `filled-${file.name}`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(href), 1000);
      const filled = response.headers.get("x-clauselens-filled");
      const unfilled = response.headers.get("x-clauselens-unfilled");
      setFillStatus(
        `Downloaded the form. Filled fields: ${filled}. Unfilled fields: ${unfilled}. Review before using it.`,
      );
    } catch (cause) {
      setFillStatus("");
      setDocumentError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setUploading(false);
    }
  }

  async function removeDocument(id: string) {
    setUploading(true);
    setDocumentError(null);
    try {
      const response = await fetch(`/api/documents/${id}`, {
        method: "DELETE",
      });
      if (!response.ok)
        throw new Error(errorMessage(await response.json(), response.status));
      setDocuments((current) => current?.filter((doc) => doc.id !== id) ?? []);
      if (selected === id) setSelected("");
      setResult(null);
    } catch (cause) {
      setDocumentError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setUploading(false);
    }
  }

  async function ask(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = question.trim();
    if (trimmed.length < 3 || loading || (UPLOADS && !documents?.length))
      return;

    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const response = await fetch(
        UPLOADS ? "/api/documents/ask" : "/api/ask",
        {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            question: trimmed,
            ...(k && { k: Number(k) }),
            ...(UPLOADS && selected && { document_id: selected }),
          }),
        },
      );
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
    <>
      <header className="topbar">
        <div className="shell topbar-inner">
          <a href="/" className="wordmark">
            <span className="brand-mark" aria-hidden="true" />
            ClauseLens
          </a>
          <nav className="topbar-nav" aria-label="Workspace">
            {UPLOADS && <a href="#documents-heading">Documents</a>}
            <a href="#question-heading">Ask</a>
            {UPLOADS && <a href="#template-heading">Fill a form</a>}
          </nav>
          <a className="topbar-action" href="#workspace">
            Open workspace
          </a>
        </div>
      </header>
      <main>
        <section className="editorial-hero" aria-labelledby="hero-title">
          <div className="shell hero-content">
            <h1 id="hero-title">
              <span className="hero-lead">Read the</span>
              <span className="hero-display">fine print.</span>
            </h1>
            <p className="hero-note">
              {UPLOADS
                ? "Ask questions, follow answers back to their sources, and fill forms from the documents you upload."
                : "Search 50 commercial contracts and trace each answer to the source page."}
            </p>
            <a
              className="hero-action"
              href={UPLOADS ? "#documents-heading" : "#question-heading"}
            >
              {UPLOADS ? "Add a document" : "Ask a question"}{" "}
              <span aria-hidden="true">↘</span>
            </a>
          </div>
        </section>
        <div className="shell workspace-shell" id="workspace">
          <div className="masthead">
            <h2>{UPLOADS ? "Ask your documents" : "Ask the contracts"}</h2>
            <p className="tagline">
              {UPLOADS
                ? "Find answers with source citations, or use your documents to fill a form."
                : "Find answers across 50 commercial contracts with citations to the source pages."}
            </p>
          </div>

          <div className={UPLOADS ? "workspace-grid" : "workspace-grid corpus"}>
            {UPLOADS && (
              <aside className="library" aria-label="Document tools">
                <section
                  className="panel documents"
                  aria-labelledby="documents-heading"
                >
                  <div className="panel-heading">
                    <h2 id="documents-heading">Your documents</h2>
                    {documents !== null && <Badge label={documents.length} />}
                  </div>
                  <label className="upload-control" htmlFor="pdf">
                    <span className="plus" aria-hidden="true">
                      +
                    </span>
                    <span>
                      {uploading
                        ? "Updating workspace…"
                        : "Add a source document"}
                    </span>
                  </label>
                  <input
                    id="pdf"
                    className="file-input"
                    type="file"
                    aria-describedby="source-help"
                    accept=".pdf,.docx,.txt"
                    disabled={uploading || loading || documents === null}
                    onChange={(event) => {
                      const file = event.currentTarget.files?.[0];
                      event.currentTarget.value = "";
                      if (file) void upload(file);
                    }}
                  />
                  <p className="muted small file-help" id="source-help">
                    PDF, DOCX, or TXT, up to 10 MB
                  </p>
                  <div role="status">
                    {documentError && (
                      <p className="notice error">{documentError}</p>
                    )}
                    {documents === null && !documentError && (
                      <p className="muted small">Loading your documents…</p>
                    )}
                  </div>
                  {!!documents?.length && (
                    <>
                      <label className="field-label" htmlFor="document-scope">
                        Use as sources
                      </label>
                      <select
                        id="document-scope"
                        value={selected}
                        disabled={loading || uploading}
                        onChange={(event) => {
                          setSelected(event.target.value);
                          setResult(null);
                        }}
                      >
                        <option value="">All uploaded documents</option>
                        {documents.map((doc) => (
                          <option key={doc.id} value={doc.id}>
                            {doc.name}
                          </option>
                        ))}
                      </select>
                      <ul className="document-list">
                        {documents.map((doc) => (
                          <li key={doc.id}>
                            <span className="document-name">
                              {doc.name}
                              <small>{documentExtent(doc)}</small>
                            </span>
                            <Button
                              variant="ghost"
                              size="sm"
                              isDisabled={uploading || loading}
                              label={`Remove ${doc.name}`}
                              onClick={() => void removeDocument(doc.id)}
                            >
                              Remove
                            </Button>
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                </section>
                <section
                  className="panel template"
                  aria-labelledby="template-heading"
                >
                  <h2 id="template-heading">Fill a template</h2>
                  <p className="muted small" id="template-help">
                    Use a fillable PDF or a Word file with placeholders like{" "}
                    <code>{"{{ full_name }}"}</code>.
                  </p>
                  <label
                    className="upload-control secondary"
                    htmlFor="template"
                  >
                    Choose a template
                  </label>
                  <input
                    id="template"
                    className="file-input"
                    type="file"
                    accept=".pdf,.docx"
                    disabled={uploading || loading || !documents?.length}
                    aria-describedby="template-help"
                    onChange={(event) => {
                      const file = event.currentTarget.files?.[0];
                      event.currentTarget.value = "";
                      if (file) void fill(file);
                    }}
                  />
                  {!documents?.length && (
                    <p className="muted small file-help">
                      Add a source document first.
                    </p>
                  )}
                  {fillStatus && (
                    <p className="muted small" role="status">
                      {fillStatus}
                    </p>
                  )}
                </section>
              </aside>
            )}

            <section
              className="panel reading-room"
              aria-labelledby="question-heading"
            >
              <form className="ask" onSubmit={ask}>
                <h2 id="question-heading">Ask a question</h2>
                <div className="row">
                  <TextArea
                    label="Ask a question"
                    isLabelHidden
                    width="100%"
                    value={question}
                    onChange={setQuestion}
                    placeholder={
                      UPLOADS
                        ? "What would you like to find out?"
                        : "What law governs this agreement?"
                    }
                    htmlMaxLength={2000}
                    autoComplete="off"
                    rows={2}
                  />
                </div>
                <div className="question-actions">
                  <label className="field-label" htmlFor="passage-count">
                    Passages
                  </label>
                  <select
                    id="passage-count"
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
                  <Button
                    type="submit"
                    className="ask-submit"
                    variant="primary"
                    size="lg"
                    label={loading ? "Asking…" : "Ask question"}
                    isLoading={loading}
                    isDisabled={
                      uploading ||
                      question.trim().length < 3 ||
                      (UPLOADS && !documents?.length)
                    }
                  />
                </div>
                <div className="examples">
                  {(UPLOADS ? WORKSPACE_EXAMPLES : EXAMPLES).map((example) => (
                    <Button
                      key={example}
                      label={example}
                      variant="secondary"
                      size="sm"
                      onClick={() => setQuestion(example)}
                    />
                  ))}
                </div>
              </form>

              {(loading || error) && (
                <div className="status" role="status" aria-live="polite">
                  {loading && (
                    <p className="muted">
                      Retrieving passages, then generating an answer…
                    </p>
                  )}
                  {error && (
                    <div className="notice error">
                      <strong>Request failed.</strong> {error}
                    </div>
                  )}
                </div>
              )}

              {!result && !loading && !error && (
                <div className="answer-empty">
                  <span className="paper-mark" aria-hidden="true">
                    <i />
                    <i />
                    <i />
                  </span>
                  <div>
                    <h3>Answers with sources</h3>
                    <p>
                      {UPLOADS && !documents?.length
                        ? "Add a document, then ask a question to see the answer and its supporting passages."
                        : "Ask a question to see the answer and the passages it draws from."}
                    </p>
                  </div>
                </div>
              )}

              {result && (
                <section className="result">
                  {result.answer ? (
                    <article className="answer">
                      <div className="answer-head">
                        <span
                          className={
                            result.grounded ? "badge ok" : "badge warn"
                          }
                        >
                          {result.grounded
                            ? "Citations included"
                            : "No citations"}
                        </span>
                      </div>
                      <p>{result.answer}</p>
                    </article>
                  ) : (
                    <div className="notice warn">
                      <strong>No answer generated.</strong>{" "}
                      {result.answer_error ??
                        "The response contained neither an answer nor an error."}
                      <span className="muted">
                        {" "}
                        The retrieved passages below are still what the service
                        would answer from.
                      </span>
                    </div>
                  )}

                  <div className="cited-pages">
                    <h3>Sources cited</h3>
                    {result.cited_ranks.length > 0 ? (
                      <ul className="chips">
                        {result.cited_ranks.map((rank) => {
                          const citation = result.citations[rank - 1];
                          if (!citation) return null;
                          return (
                            <li key={rank}>
                              <a
                                href={`#passage-${rank}`}
                                className="page-chip"
                              >
                                <span className="rank">[{rank}]</span>{" "}
                                {UPLOADS
                                  ? citation.doc_id
                                  : shortDoc(citation.doc_id)}{" "}
                                {citation.locator ?? `p${citation.page}`}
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

                  <h3>
                    Retrieved passages{" "}
                    <span className="muted small">
                      ({result.citations.length})
                    </span>
                  </h3>
                  <ol className="passages">
                    {result.citations.map((citation) => (
                      <li
                        key={citation.chunk_id}
                        id={`passage-${citation.rank}`}
                        className={
                          cited.has(citation.rank) ? "passage cited" : "passage"
                        }
                      >
                        <div className="passage-head">
                          <span className="rank">[{citation.rank}]</span>
                          <span className="doc" title={citation.doc_id}>
                            {UPLOADS
                              ? citation.doc_id
                              : shortDoc(citation.doc_id)}
                          </span>
                          <span className="page">
                            {citation.locator ?? `page ${citation.page}`}
                          </span>
                          {cited.has(citation.rank) && (
                            <span className="badge ok small">cited</span>
                          )}
                        </div>
                        <p className="text">{citation.text}</p>
                      </li>
                    ))}
                  </ol>

                  <details className="timings muted small">
                    <summary>Run details</summary>
                    <p>
                      Retrieval {result.retrieval_ms} ms
                      {generationLabel
                        ? ` · generation ${generationLabel}`
                        : ""}
                      {result.answer_model ? ` · ${result.answer_model}` : ""}
                    </p>
                  </details>
                </section>
              )}
            </section>
          </div>
          <footer className="workspace-footer muted small">
            For informational use only. Seek qualified legal advice before
            relying on an answer.
          </footer>
        </div>
      </main>
    </>
  );
}
