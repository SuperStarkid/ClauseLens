"""The only module that opens PDFs. pdfplumber -> one text string per page.

Page numbers are 1-based in pdfplumber's page order, which is the page a human sees
in a viewer for these born-digital CUAD contracts. That matters because a citation
is only honest if `page` means the page a reader can turn to.

De-hyphenation note (a known eval hazard): a line ending in "-" is joined to the
next line keeping the hyphen, so "non-\\ncompete" becomes "non-compete" (right) but
a word wrapped mid-word becomes "indemnifi-cation" (wrong). We keep the hyphen
rather than deleting it because genuine compounds are common in these contracts.
TODO: Step 4 counts gold answers we could *not* locate in the extracted text; if
those misses are hyphenation-driven, revisit this rule with the evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pdfplumber


@dataclass(slots=True)
class Page:
    """One extracted PDF page. `number` is 1-based."""

    number: int
    text: str


def read_pages(pdf_path: Path) -> list[Page]:
    """Extract every page's text. Pages with no text layer come back as empty strings."""
    pages: list[Page] = []
    with pdfplumber.open(pdf_path) as pdf:
        for index, page in enumerate(pdf.pages, start=1):
            pages.append(Page(number=index, text=_tidy(page.extract_text() or "")))
    return pages


def _tidy(text: str) -> str:
    """Soft hyphens out, line-ending hyphens kept, hard wraps collapsed to spaces."""
    text = text.replace("\u00ad", "")
    text = re.sub(r"-\r?\n\s*", "-", text)
    text = re.sub(r"\s*\r?\n\s*", " ", text)
    return re.sub(r"[ \t\u00a0]+", " ", text).strip()
