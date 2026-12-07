"""Exercise the uploaded PDF API against a real PDF and a temporary SQLite index."""

import io
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from unittest.mock import patch

from fastapi.testclient import TestClient
from docx import Document as WordDocument
from PIL import Image
from pypdf import PdfReader

from packages.core.models.stub import StubModel
from services.api import documents
from services.api import file_formats

WORD_MIME = file_formats.CONTENT_TYPES[".docx"]


def text_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 10 120 Td ({text}) Tj ET".encode()
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200]"
        b" /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
    )
    return _assemble_pdf(objects)


def form_pdf() -> bytes:
    return _assemble_pdf((
        b"<< /Type /Catalog /Pages 2 0 R /AcroForm 5 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Annots [4 0 R] >>",
        b"<< /Type /Annot /Subtype /Widget /FT /Tx /T (Full Name) /V () /Rect [20 120 300 150]"
        b" /P 3 0 R /F 4 /DA (/Helv 12 Tf 0 g) >>",
        b"<< /Fields [4 0 R] /DR << /Font << /Helv 6 0 R >> >> /DA (/Helv 12 Tf 0 g) >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ))


def word_bytes(document) -> bytes:
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def _assemble_pdf(objects: tuple[bytes, ...]) -> bytes:
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    start = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return bytes(pdf)


class DocumentWorkspaceTests(unittest.TestCase):
    def setUp(self):
        path = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict("os.environ", {
            "CLAUSELENS_DATA_DIR": path, "CLAUSELENS_ACCESS_CODE": "test-code",
            "CLAUSELENS_SECURE_COOKIES": "0",
            "CLAUSELENS_PUBLIC_ACCESS": "0",
        }))
        self.client = self.enterContext(TestClient(documents.app))
        self.auth = ("clauselens", "test-code")

    def upload(self, name, text):
        response = self.client.post(
            "/documents", params={"name": name}, content=text_pdf(text),
            headers={"content-type": "application/pdf"}, auth=self.auth,
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    def test_upload_scope_cite_and_delete(self):
        self.assertEqual(self.client.get("/documents").status_code, 401)
        self.assertEqual(self.client.get("/documents", auth=self.auth).json(), [])
        contract = self.upload("Contract.pdf", "Termination requires thirty days written notice.")
        self.upload("Amendment.pdf", "Termination requires sixty days written notice.")
        with patch.object(documents, "get_model", return_value=StubModel(
            '{"answer":"Thirty days written notice.","citations":[1]}'
        )) as model:
            response = self.client.post("/ask", json={
                "question": "How much termination notice is required?", "document_id": contract,
            }, auth=self.auth)
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(result["answer"], "Thirty days written notice.")
            self.assertEqual(result["cited_ranks"], [1])
            self.assertEqual([(c["doc_id"], c["page"]) for c in result["citations"]], [
                ("Contract.pdf", 1),
            ])
            empty = self.client.post("/ask", json={"question": "How many pineapples?"}, auth=self.auth)
            self.assertEqual(empty.json()["citations"], [])
            model.assert_called_once()

        self.client.cookies.clear()
        self.assertEqual(self.client.get("/documents", auth=self.auth).json(), [])
        self.assertEqual(self.client.delete(f"/documents/{contract}", auth=self.auth).status_code, 404)
        self.assertEqual(self.client.post("/ask", json={
            "question": "termination notice", "document_id": contract,
        }, auth=self.auth).status_code, 404)

    def test_remove_and_reject_invalid_pdf(self):
        contract = self.upload("Contract.pdf", "Termination requires thirty days written notice.")
        self.assertEqual(self.client.delete(f"/documents/{contract}", auth=self.auth).status_code, 204)
        self.assertEqual(self.client.get("/documents", auth=self.auth).json(), [])
        result = self.client.post("/ask", json={"question": "termination notice"}, auth=self.auth)
        self.assertEqual(result.json()["citations"], [])
        invalid = self.client.post(
            "/documents", params={"name": "Bad.pdf"}, content=b"not pdf",
            headers={"content-type": "application/pdf"}, auth=self.auth,
        )
        self.assertEqual(invalid.status_code, 415)

    def test_public_access_keeps_document_collections_separate(self):
        with patch.dict("os.environ", {"CLAUSELENS_PUBLIC_ACCESS": "1", "CLAUSELENS_ACCESS_CODE": ""}):
            self.assertEqual(self.client.get("/documents").json(), [])
            uploaded = self.client.post(
                "/documents", params={"name": "Public-source.txt"},
                content=b"Termination requires a notice period.",
                headers={"content-type": "text/plain"},
            )
            self.assertEqual(uploaded.status_code, 201, uploaded.text)
            self.assertEqual(len(self.client.get("/documents").json()), 1)
            self.client.cookies.clear()
            self.assertEqual(self.client.get("/documents").json(), [])
            self.assertEqual(
                self.client.delete("/documents/" + uploaded.json()["id"]).status_code, 404
            )

    def test_workspace_retrieval_and_abstention(self):
        notice = self.upload("Service.pdf", "Termination notice requires thirty days.")
        warranty = self.upload("Warranty.pdf", "The product warranty lasts five years.")
        cases = (
            (notice, "How much termination notice is required?", "Service.pdf"),
            (warranty, "How much termination notice is required?", None),
            (None, "How long does the product warranty last?", "Warranty.pdf"),
            (None, "What is the termination arbitration forum?", None),
            (None, "Who provides cybersecurity insurance coverage?", None),
        )
        with patch.object(documents, "get_model", return_value=None):
            for doc_id, question, expected in cases:
                with self.subTest(question=question, doc_id=doc_id):
                    response = self.client.post("/ask", json={
                        "question": question, "document_id": doc_id,
                    }, auth=self.auth)
                    self.assertEqual(response.status_code, 200)
                    result = response.json()
                    if expected:
                        self.assertEqual(result["citations"][0]["doc_id"], expected)
                        self.assertTrue(result["citations"][0]["source_verified"])
                    else:
                        self.assertEqual(result["citations"], [])
                        self.assertIn("Not found", result["answer_error"])

    def test_mismatched_quote_is_suppressed(self):
        source = self.upload("Terms.pdf", "Termination notice requires thirty days.")
        with patch.object(documents, "get_model", return_value=StubModel(
            '{"answer":"The required notice is “ten days”.","citations":[1]}'
        )):
            response = self.client.post("/ask", json={
                "question": "How much termination notice is required?", "document_id": source,
            }, auth=self.auth)
        body = response.json()
        self.assertIsNone(body["answer"])
        self.assertIn("quotation", body["answer_error"])

    def test_no_model_returns_a_short_exact_excerpt(self):
        source = self.upload(
            "Terms.pdf",
            "This file has common terms. Termination notice requires thirty days. Payment is due Monday.",
        )
        with patch.object(documents, "get_model", return_value=None):
            response = self.client.post("/ask", json={
                "question": "How much termination notice is required?", "document_id": source,
            }, auth=self.auth)
        result = response.json()
        self.assertIsNone(result["answer"])
        self.assertEqual(result["quick_excerpt"], {
            "rank": 1, "text": "Termination notice requires thirty days.",
        })
        self.assertIn(result["quick_excerpt"]["text"], result["citations"][0]["text"])

    def test_workspace_generation_asks_for_plain_language(self):
        source = self.upload("Terms.pdf", "Termination notice requires thirty days.")
        model = StubModel('{"answer":"Give thirty days of notice.","citations":[1]}')
        with (
            patch.object(documents, "get_model", return_value=model),
            patch.object(model, "generate", wraps=model.generate) as generate,
        ):
            response = self.client.post("/ask", json={
                "question": "How much termination notice is required?", "document_id": source,
            }, auth=self.auth)
        result = response.json()
        self.assertEqual(result["answer"], "Give thirty days of notice.")
        self.assertEqual(result["prompt_version"], "workspace-v3")
        self.assertIn("direct answer in everyday words", generate.call_args.args[0])

    def test_indexed_excerpt_must_match_the_extracted_page(self):
        source = self.upload("Terms.pdf", "Termination notice requires thirty days.")
        with closing(sqlite3.connect(documents.app.state.db_path)) as conn, conn:
            conn.execute("UPDATE passages SET text = ? WHERE doc_id = ?",
                         ("Termination notice requires ten days.", source.replace("-", "")))
        with patch.object(documents, "get_model") as model:
            response = self.client.post("/ask", json={
                "question": "How much termination notice is required?", "document_id": source,
            }, auth=self.auth)
        self.assertEqual(response.json()["citations"], [])
        model.assert_not_called()

    def test_expired_sources_are_hidden_and_cleaned(self):
        source = self.upload("Terms.pdf", "Termination notice requires thirty days.")
        doc_id = source.replace("-", "")
        db_path = documents.app.state.db_path
        with closing(sqlite3.connect(db_path)) as conn, conn:
            conn.execute("UPDATE documents SET created_at = ? WHERE id = ?",
                         (int(time.time()) - documents.RETENTION_SECONDS - 1, doc_id))
        self.assertEqual(self.client.get("/documents", auth=self.auth).json(), [])
        documents.remove_expired_documents(db_path)
        with closing(sqlite3.connect(db_path)) as conn:
            for table in ("documents", "passages", "extracted_sections"):
                self.assertEqual(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_site_generation_limit_survives_workspace_switch(self):
        payload = {"question": "How much termination notice is required?"}
        with (
            patch.object(documents, "SITE_GENERATIONS_PER_DAY", 1),
            patch.object(documents, "get_model", return_value=StubModel(
                '{"answer":"Thirty days.","citations":[1]}'
            )),
        ):
            self.upload("First.pdf", "Termination notice requires thirty days.")
            first = self.client.post("/ask", json=payload, auth=self.auth)
            self.assertEqual(first.json()["answer"], "Thirty days.")
            self.client.cookies.clear()
            self.upload("Second.pdf", "Termination notice requires thirty days.")
            second = self.client.post("/ask", json=payload, auth=self.auth)
            self.assertIsNone(second.json()["answer"])
            self.assertIn("generation limit", second.json()["answer_error"])
            self.assertTrue(second.json()["citations"])
            self.assertGreater(int(second.headers["Retry-After"]), 0)

    def test_upload_word_text_and_scans_with_accurate_locations(self):
        word = WordDocument()
        word.add_paragraph("The warranty covers five years.")
        scan = io.BytesIO()
        Image.new("RGB", (400, 200), "white").save(scan, "PDF")
        sources = (
            ("Terms.docx", WORD_MIME, word_bytes(word), "warranty", "paragraph 1"),
            ("Notice.txt", "text/plain", b"\nTermination requires notice.", "termination", "line 2"),
            ("Scan.pdf", "application/pdf", scan.getvalue(), "payment", "page 1"),
        )
        with patch.object(file_formats, "_ocr", return_value="Payment is due in thirty days.") as ocr:
            for name, mime, data, question, locator in sources:
                with self.subTest(name=name):
                    uploaded = self.client.post(
                        "/documents", params={"name": name}, content=data,
                        headers={"content-type": mime}, auth=self.auth,
                    )
                    self.assertEqual(uploaded.status_code, 201, uploaded.text)
                    with patch.object(documents, "get_model", return_value=None):
                        result = self.client.post("/ask", json={
                            "question": question, "document_id": uploaded.json()["id"],
                        }, auth=self.auth)
                    self.assertEqual(result.json()["citations"][0]["locator"], locator)
            ocr.assert_called_once()

    def test_fill_word_and_pdf_using_only_supported_values(self):
        source = self.upload("Applicant.pdf", "Full Name: Ada Lovelace. Reference: 100.")
        word = WordDocument()
        paragraph = word.add_paragraph("Name: ")
        paragraph.add_run("{{ full_").bold = True
        paragraph.add_run("name }}")
        word.add_paragraph("Reference: {{ reference }}")
        with patch.object(documents, "get_model", return_value=StubModel('{"1":"Ada Lovelace","2":"10"}')):
            response = self.client.post(
                "/fill", params={"name": "Blank.docx", "document_id": source},
                content=word_bytes(word), headers={"content-type": WORD_MIME}, auth=self.auth,
            )
            self.assertEqual(response.status_code, 200, response.text if not response.is_success else "")
            self.assertEqual(response.headers["X-ClauseLens-Filled"], "1")
            self.assertEqual(response.headers["X-ClauseLens-Unfilled"], "1")
            filled = WordDocument(io.BytesIO(response.content))
            self.assertEqual(filled.paragraphs[0].text, "Name: Ada Lovelace")
            self.assertTrue(filled.paragraphs[0].runs[1].bold)
            self.assertEqual(filled.paragraphs[1].text, "Reference: {{ reference }}")
            response = self.client.post(
                "/fill", params={"name": "Blank.pdf", "document_id": source},
                content=form_pdf(), headers={"content-type": "application/pdf"}, auth=self.auth,
            )
            self.assertEqual(response.status_code, 200, response.text if not response.is_success else "")
            filled_pdf = PdfReader(io.BytesIO(response.content))
            self.assertEqual(filled_pdf.get_fields()["Full Name"]["/V"], "Ada Lovelace")
            self.assertIn("/N", filled_pdf.pages[0]["/Annots"][0].get_object()["/AP"])
        self.client.cookies.clear()
        no_access = self.client.post(
            "/fill", params={"name": "Blank.pdf", "document_id": source},
            content=form_pdf(), headers={"content-type": "application/pdf"}, auth=self.auth,
        )
        self.assertEqual(no_access.status_code, 404)
