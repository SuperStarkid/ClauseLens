"""Read source documents and fill explicitly supported template formats."""

from __future__ import annotations

import io
import re
import subprocess
from zipfile import ZipFile

import pdfplumber
from docx import Document
from docx.text.paragraph import Paragraph
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject

from services.ingest.extract import _tidy

MAX_PDF_PAGES = 100
PLACEHOLDER = re.compile(r"\{\{\s*([\w .-]{1,80}?)\s*\}\}")
CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
}


class FileFormatError(ValueError):
    """A document cannot be processed in its current format."""


def word_document(data: bytes | bytearray):
    with ZipFile(io.BytesIO(data)) as package:
        entries = package.infolist()
        if len(entries) > 2048 or sum(item.file_size for item in entries) > 50 * 1024 * 1024:
            raise FileFormatError("The Word file expands beyond the document limit.")
        if "word/document.xml" not in package.namelist():
            raise FileFormatError("Upload a valid .docx file.")
    return Document(io.BytesIO(data))


def _paragraphs(document):
    # Body paragraphs and table cells in reading order. Each XML paragraph is visited once.
    for element in document.element.body.xpath(".//w:p"):
        yield Paragraph(element, document)


def _ocr(page) -> str:
    if page.width > 1800 or page.height > 1800:
        raise FileFormatError("A scanned PDF page is too large for OCR.")
    image = io.BytesIO()
    page.to_image(resolution=180).original.save(image, "PNG")
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng"],
            input=image.getvalue(), capture_output=True, check=True, timeout=12,
        )
    except FileNotFoundError as exc:
        raise FileFormatError("Scanned PDFs need Tesseract OCR on this server.") from exc
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        raise FileFormatError("OCR could not read a page. Try a shorter PDF with a text layer.") from exc
    return result.stdout.decode("utf-8", errors="replace")


def source_sections(suffix: str, data: bytes | bytearray):
    if suffix == ".txt":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise FileFormatError("Save the text file as UTF-8 and upload it again.") from exc
        for number, line in enumerate(text.splitlines(), 1):
            yield number, line
    elif suffix == ".docx":
        for number, paragraph in enumerate(_paragraphs(word_document(data)), 1):
            yield number, paragraph.text
    else:
        if not data.startswith(b"%PDF-"):
            raise FileFormatError("Upload a valid PDF file.")
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > MAX_PDF_PAGES:
                raise FileFormatError(f"PDFs may contain up to {MAX_PDF_PAGES} pages.")
            scanned = 0
            for number, page in enumerate(pdf.pages, 1):
                text = page.extract_text() or ""
                if not text.strip() and page.images:
                    scanned += 1
                    if scanned > 10:
                        raise FileFormatError("Upload up to 10 scanned pages in a single PDF.")
                    text = _ocr(page)
                page.close()
                yield number, _tidy(text)


def _pdf_widgets(reader):
    widgets = {}
    for page in reader.pages:
        for ref in page.get("/Annots", []):
            widget = ref.get_object()
            if widget.get("/Subtype") != "/Widget":
                continue
            parts = []
            field = widget
            ancestors = set()
            while field is not None:
                if id(field) in ancestors:
                    raise FileFormatError("The form has an invalid field hierarchy.")
                ancestors.add(id(field))
                if field.get("/T"):
                    parts.append(str(field["/T"]))
                parent = field.get("/Parent")
                field = parent.get_object() if parent else None
            widgets.setdefault(".".join(reversed(parts)), []).append(widget)
    return widgets


def template_fields(suffix: str, data: bytes | bytearray) -> list[str]:
    if suffix == ".docx":
        return list(dict.fromkeys(
            field.group(1)
            for paragraph in _paragraphs(word_document(data))
            for field in PLACEHOLDER.finditer("".join(run.text for run in paragraph.runs))
        ))
    reader = PdfReader(io.BytesIO(data))
    if len(reader.pages) > MAX_PDF_PAGES:
        raise FileFormatError(f"PDFs may contain up to {MAX_PDF_PAGES} pages.")
    fields = reader.get_fields() or {}
    if any(field.get("/FT") == "/Sig" and field.get("/V") for field in fields.values()):
        raise FileFormatError("Upload an unsigned copy of the PDF form.")
    widgets = _pdf_widgets(reader)
    return [
        name for name, field in fields.items()
        if field.get("/FT") == "/Tx" and not field.get("/V") and name in widgets
        and not int(field.get("/Ff", 0)) & 1
    ]


def fill_template(suffix: str, data: bytes | bytearray, values: dict[str, str]) -> bytes:
    output = io.BytesIO()
    if suffix == ".docx":
        document = word_document(data)
        for paragraph in _paragraphs(document):
            runs = paragraph.runs
            offsets = [0]
            for run in runs:
                offsets.append(offsets[-1] + len(run.text))
            matches = PLACEHOLDER.finditer("".join(run.text for run in runs))
            for match in reversed(list(matches)):
                value = values.get(match.group(1))
                if value is None:
                    continue
                start, end = match.span()
                for index, run in enumerate(runs):
                    if offsets[index] < end and offsets[index + 1] > start:
                        prefix = run.text[:max(0, start - offsets[index])]
                        suffix_text = run.text[max(0, end - offsets[index]):]
                        run.text = prefix + (value if offsets[index] <= start else "") + suffix_text
        document.save(output)
    else:
        reader = PdfReader(io.BytesIO(data))
        fields = reader.get_fields() or {}
        for name, value in values.items():
            max_length = fields[name].get("/MaxLen")
            if max_length and len(value) > max_length:
                raise FileFormatError(f"The value is too long for {name!r}.")
        writer = PdfWriter(clone_from=reader)
        writer.update_page_form_field_values(None, values, auto_regenerate=False)
        writer.write(output)
        written = PdfReader(io.BytesIO(output.getvalue()))
        fields = written.get_fields() or {}
        widgets = _pdf_widgets(written)
        for name, value in values.items():
            if str(fields.get(name, {}).get("/V")) != value or not widgets.get(name):
                raise FileFormatError(f"The filled PDF could not verify the field {name!r}.")
            for widget in widgets[name]:
                parent = widget.get("/Parent")
                effective_value = widget.get("/V", parent.get_object().get("/V") if parent else None)
                appearance = widget.get("/AP", {}).get(NameObject("/N"))
                if str(effective_value) != value or appearance is None:
                    raise FileFormatError(f"The filled PDF could not verify the appearance of {name!r}.")
    return output.getvalue()
