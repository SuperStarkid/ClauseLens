import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";

async function forward(request: NextRequest, context: RouteContext<"/api/documents/[[...path]]">) {
  if (process.env.NEXT_PUBLIC_CLAUSELENS_UPLOADS !== "1") {
    return NextResponse.json({ detail: "Document workspaces are disabled." }, { status: 404 });
  }
  const { path = [] } = await context.params;
  const action = path[0];
  let upstreamPath = "/documents";
  if (request.method === "POST" && path.length === 1 && (action === "ask" || action === "fill")) {
    upstreamPath = "/" + action;
  } else if (request.method === "DELETE" && action && path.length === 1) {
    upstreamPath += "/" + encodeURIComponent(action);
  } else if (path.length) {
    return NextResponse.json({ detail: "Unknown workspace route." }, { status: 404 });
  }

  const headers = new Headers();
  for (const key of ["authorization", "cookie", "content-type"]) {
    const value = request.headers.get(key);
    if (value) headers.set(key, value);
  }
  const base = process.env.API_BASE_URL ?? "http://127.0.0.1:8000";
  try {
    const options: RequestInit & { duplex: "half" } = {
      method: request.method,
      headers,
      body: request.method === "POST" ? request.body : null,
      duplex: "half",
      signal: AbortSignal.timeout(170_000),
      cache: "no-store",
    };
    const upstream = await fetch(new URL(upstreamPath + request.nextUrl.search, base), options);
    const responseHeaders = new Headers({ "cache-control": "no-store" });
    for (const key of [
      "content-type", "www-authenticate", "set-cookie", "content-disposition",
      "x-clauselens-filled", "x-clauselens-unfilled",
      "retry-after",
    ]) {
      const value = upstream.headers.get(key);
      if (value) responseHeaders.set(key, value);
    }
    return new NextResponse(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return NextResponse.json(
      { detail: "The document service is temporarily unavailable." },
      { status: 502 },
    );
  }
}

export { forward as GET, forward as POST, forward as DELETE };
