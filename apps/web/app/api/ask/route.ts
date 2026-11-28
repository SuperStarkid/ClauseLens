/**
 * Thin proxy to the FastAPI service (D4: one code path).
 *
 * Retrieval and generation live in Python. This route forwards the question and relays the
 * upstream status and body untouched, so the UI can never show a page the eval would not
 * retrieve, and a 422 from FastAPI stays a 422 here instead of becoming a generic 500.
 *
 * The only additions are operational: a bounded timeout (generation was measured at 7-118 s
 * on the free tier) and a clear 502 when the API is not running, which is the single most
 * likely failure in local development.
 */

import { NextResponse } from "next/server";

const API_BASE = (process.env.API_BASE_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");

// Generation can legitimately take ~2 minutes; the UI shows a spinner meanwhile.
const UPSTREAM_TIMEOUT_MS = 180_000;

export const dynamic = "force-dynamic";

function badRequest(detail: string) {
  return NextResponse.json({ detail }, { status: 400 });
}

export async function POST(request: Request) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return badRequest("request body must be JSON");
  }
  if (typeof body !== "object" || body === null || Array.isArray(body)) {
    return badRequest("request body must be a JSON object");
  }

  const { question, k } = body as { question?: unknown; k?: unknown };
  if (typeof question !== "string" || question.trim().length < 3) {
    return badRequest("question must be a string of at least 3 characters");
  }
  const payload: { question: string; k?: number } = { question };
  if (k !== undefined) {
    if (typeof k !== "number" || !Number.isInteger(k) || k < 1 || k > 20) {
      return badRequest("k must be an integer between 1 and 20");
    }
    payload.k = k;
  }

  let upstream: Response;
  try {
    upstream = await fetch(`${API_BASE}/ask`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload),
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error);
    return NextResponse.json(
      {
        detail:
          `API unreachable at ${API_BASE} (${reason}). Start it with: ` +
          `uv run python -m uvicorn services.api.app:app --host 127.0.0.1 --port 8000`,
      },
      { status: 502 },
    );
  }

  const text = await upstream.text();
  return new NextResponse(text, {
    status: upstream.status,
    headers: { "content-type": upstream.headers.get("content-type") ?? "application/json" },
  });
}
