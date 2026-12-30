"""Turn an uploaded resume/JD file (pdf, docx, or plain text) into raw text.

Real-world resumes are unpredictable (multi-column layouts, tables, scanned
images, odd encodings). This module intentionally does the simple, robust
thing - plain text extraction - and leaves "make sense of the mess" to the
LLM-assisted parsing step, rather than trying to perfectly reconstruct
layout here.
"""
from __future__ import annotations

from pathlib import Path


class UnsupportedFileTypeError(Exception):
    pass


def extract_text(path: str | Path) -> str:
    path = Path(path)
    suffix = path.suffix.lower()

    if suffix == ".txt" or suffix == ".md":
        return path.read_text(encoding="utf-8", errors="replace")

    if suffix == ".pdf":
        return _extract_pdf(path)

    if suffix == ".docx":
        return _extract_docx(path)

    raise UnsupportedFileTypeError(
        f"Unsupported file type '{suffix}' for {path.name}. "
        f"Supported: .txt, .md, .pdf, .docx"
    )


def _extract_pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            # A single malformed page shouldn't kill extraction of the rest -
            # real-world PDFs (esp. resumes exported from design tools) can
            # have pages pypdf chokes on.
            continue
    return "\n".join(pages)


def _extract_docx(path: Path) -> str:
    import docx  # python-docx

    doc = docx.Document(str(path))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text.strip():
                    parts.append(cell.text)
    return "\n".join(parts)
