import { timingSafeEqual } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

export function proxy(request: NextRequest) {
  if (process.env.NEXT_PUBLIC_CLAUSELENS_UPLOADS !== "1") return NextResponse.next();
  if (process.env.CLAUSELENS_PUBLIC_ACCESS === "1") return NextResponse.next();
  const code = process.env.CLAUSELENS_ACCESS_CODE;
  if (!code) return new NextResponse("Workspace access is being configured.", { status: 503 });

  const expected = Buffer.from("Basic " + Buffer.from("clauselens:" + code).toString("base64"));
  const supplied = Buffer.from(request.headers.get("authorization") ?? "");
  if (supplied.length === expected.length && timingSafeEqual(supplied, expected)) {
    return NextResponse.next();
  }
  return new NextResponse("Sign in with username clauselens and your workspace access password.", {
    status: 401,
    headers: { "WWW-Authenticate": 'Basic realm="ClauseLens"' },
  });
}

export const config = { matcher: "/" };
