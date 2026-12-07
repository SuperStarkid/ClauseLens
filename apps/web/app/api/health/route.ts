export const dynamic = "force-dynamic";

export async function GET() {
  try {
    const url = new URL("/health", process.env.API_BASE_URL ?? "http://127.0.0.1:8000");
    const response = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(3000) });
    if (response.ok) return Response.json({ status: "ok" });
  } catch {
    // The platform can retry while the Python service is starting.
  }
  return Response.json({ status: "unavailable" }, { status: 503 });
}
