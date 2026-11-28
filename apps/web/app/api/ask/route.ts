/**
 * Thin proxy to the FastAPI service (D4: one code path).
 *
 * Retrieval, validation and generation live in Python, so this route forwards the body
 * untouched and relays the upstream status and response. Validation is deliberately *not*
 * re-implemented here: duplicating FastAPI's rules in TypeScript is how the two drift apart,
 * and the UI formats whatever error shape comes back.
 *
 * The only additions are operational: a bounded timeout (generation was measured at 7-118 s on
 * the free tier) and a clear 502 when the API is not running, the most likely local failure.
 */

import { NextResponse } from "next/server";

const API_BASE = (process.env.API_BASE_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
const UPSTREAM_TIMEOUT_MS = 180_000;

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  let upstream: Response;
  try {
    upstream = await fetch(`${API_BASE}/ask`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: await request.text(),
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error);
    return NextResponse.json(
      {
        detail:
          `API unreachable at ${API_BASE} (${reason}). Start it with: ` +
          "uv run python -m uvicorn services.api.app:app --host 127.0.0.1 --port 8000",
      },
      { status: 502 },
    );
  }

  return new NextResponse(await upstream.text(), {
    status: upstream.status,
    headers: { "content-type": upstream.headers.get("content-type") ?? "application/json" },
  });
}
