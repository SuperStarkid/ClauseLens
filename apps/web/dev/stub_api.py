"""Stub of POST /ask: a fixed grounded response, for checking the web UI without generation quota.

Not the service -- no retrieval, no model, no key. It answers with an answer, `cited_ranks`
and three citations so the answer card, its cited-page chips and its cited-passage highlights
can be exercised; any question containing "error" returns the `answer_error` shape instead,
which is what the card degrades to when generation is unavailable.

    uv run python apps/web/dev/stub_api.py          # http://127.0.0.1:8001
    cd apps/web && API_BASE_URL=http://127.0.0.1:8001 bun run dev

Next runs one dev server per app: stop the one talking to the real API first.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

# Ranks 1 and 3 are cited and rank 2 is not: the chips and the "cited" highlights both come
# from `cited_ranks`, so a UI that mistook the citation list for the cited list shows three
# chips. Long doc ids are deliberate -- the chips truncate them.
CITATIONS = [
    {
        "rank": 1,
        "chunk_id": "stub-1",
        "doc_id": "neurobopharmaceuticalsinc-20190903-s-4-ex-10-36-11802165-ex-10-36-manufacturing",
        "page": 6,
        "score": 0.7597,
        "token_count": 402,
        "text": (
            "6.GOVERNING LAW The laws of the State of New York (without giving effect to its "
            "conflicts of law principles) govern all matters arising out of or relating to this "
            "Agreement and all of the transactions it contemplates, including without limitation, "
            "its validity, interpretation, construction, performance, and enforcement."
        ),
    },
    {
        "rank": 2,
        "chunk_id": "stub-2",
        "doc_id": "ferroglobeplc-20150624-f-4a-ex-10-20-9154746-ex-10-20-outsourcing-agreement",
        "page": 15,
        "score": 0.7554,
        "token_count": 311,
        "text": (
            "17. GOVERNING LAW 17.1. This Agreement shall be governed by, and construed in "
            "accordance with the laws of Spain. 18. IN WITNESS WHEREOF, the parties acknowledge "
            "that each has fully read and understood this Agreement."
        ),
    },
    {
        "rank": 3,
        "chunk_id": "stub-3",
        "doc_id": "conformisinc-20191101-10-q-ex-10-6-11861402-ex-10-6-development-agreement",
        "page": 23,
        "score": 0.7501,
        "token_count": 288,
        "text": (
            "10.7 Governing Law. This Agreement shall be governed and construed in accordance "
            "with the laws of New York State (without regard to the conflict of laws provisions "
            "thereof) and the federal laws of the United States applicable therein."
        ),
    },
]

ANSWERED = {
    "question": "what law governs this agreement?",
    "k": 3,
    "retrieval_ms": 287,
    "generation_ms": 41200,
    "answer": (
        "The agreements here are governed by different laws: under Passage [1] all matters are "
        'governed by "the laws of the State of New York (without giving effect to its conflicts '
        'of law principles)"; under Passage [3] the agreement is construed in accordance with '
        '"the laws of New York State". Passage [2] cites the laws of Spain for a different '
        "contract, so it is not the governing law of the agreement cited above."
    ),
    "answer_model": "stub-v1",
    "prompt_version": "v1",
    "cited_ranks": [1, 3],
    "grounded": True,
    "answer_error": None,
    "citations": CITATIONS,
}

# Same retrieval, no answer: the card's degraded state.
UNANSWERED = {
    **ANSWERED,
    "generation_ms": 1180,
    "answer": None,
    "answer_model": None,
    "cited_ranks": [],
    "grounded": False,
    "answer_error": 'stub: generation disabled for questions containing "error"',
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # readiness probe
        self._json({"status": "ok", "stub": True})

    def do_POST(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}

        asked = str(payload.get("question", ""))
        body = dict(UNANSWERED if "error" in asked.lower() else ANSWERED)
        body["k"] = payload.get("k", body["k"])  # the list is labelled "top {k}"
        self._json(body)

    def _json(self, body: dict) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args) -> None:  # one short line per request
        print(f"{self.command} {self.path}", flush=True)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8001
    print(f"stub /ask on http://127.0.0.1:{port}", flush=True)
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
