"""Stub of POST /ask, for developing the web UI without spending generation quota.

This is a dev fixture, not the service. It returns a fixed but realistic grounded response --
an answer, `cited_ranks: [1, 3]` and three citations -- so the answer card, the cited-page
chips and the cited-passage highlights can be exercised with no API key and no Gemini calls.

Ask a question containing "error" to get the `answer_error` shape instead (retrieval
succeeded, generation did not), which is what the card degrades to when the provider is out
of quota.

    uv run python apps/web/dev/stub_api.py            # http://127.0.0.1:8001
    uv run python apps/web/dev/stub_api.py 8123       # or another port

Then point the UI at it, from apps/web:

    API_BASE_URL=http://127.0.0.1:8001 bun run dev

Next allows one dev server per app, so stop the one talking to the real API first. The
payload below is the shape `services/api/app.py` returns; keep them in step when it changes.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

CITATIONS = [
    {
        "rank": 1,
        "chunk_id": "neurobopharmaceuticalsinc-20190903-s-4-ex-10-36-11802165-ex-10-36-manufacturing:p6:c0",
        "doc_id": "neurobopharmaceuticalsinc-20190903-s-4-ex-10-36-11802165-ex-10-36-manufacturing",
        "page": 6,
        "chunk_index": 0,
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
        "chunk_id": "ferroglobeplc-20150624-f-4a-ex-10-20-9154746-ex-10-20-outsourcing-agreement:p15:c0",
        "doc_id": "ferroglobeplc-20150624-f-4a-ex-10-20-9154746-ex-10-20-outsourcing-agreement",
        "page": 15,
        "chunk_index": 0,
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
        "chunk_id": "conformisinc-20191101-10-q-ex-10-6-11861402-ex-10-6-development-agreement:p23:c0",
        "doc_id": "conformisinc-20191101-10-q-ex-10-6-11861402-ex-10-6-development-agreement",
        "page": 23,
        "chunk_index": 0,
        "score": 0.7501,
        "token_count": 288,
        "text": (
            "10.7 Governing Law. This Agreement shall be governed and construed in accordance "
            "with the laws of New York State (without regard to the conflict of laws provisions "
            "thereof) and the federal laws of the United States applicable therein."
        ),
    },
]

# A grounded answer that cites ranks 1 and 3 but not 2: the chips and the "cited" highlights
# come from `cited_ranks`, so a UI that mistook the citation list for the cited list shows
# three chips instead of two.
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

# Same retrieval, no answer: this is the card's degraded state.
UNANSWERED = {
    **ANSWERED,
    "generation_ms": 1180,
    "answer": None,
    "answer_model": None,
    "cited_ranks": [],
    "grounded": False,
    "answer_error": 'stub: no answer generated for questions containing "error"',
}


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # /health
        self._json(200, {"status": "ok", "stub": True})

    def do_POST(self) -> None:  # /ask
        length = int(self.headers.get("content-length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json(400, {"detail": "body must be JSON"})
            return
        if not isinstance(payload, dict):
            payload = {}

        question = payload.get("question") or ANSWERED["question"]
        body = dict(UNANSWERED if "error" in str(question).lower() else ANSWERED)
        body["question"] = question
        body["k"] = payload.get("k", body["k"])
        self._json(200, body)

    def log_message(self, format: str, *args) -> None:  # keep the terminal readable
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8001
    print(f"stub /ask on http://127.0.0.1:{port}", flush=True)
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
