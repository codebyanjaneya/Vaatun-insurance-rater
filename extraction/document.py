"""PDF intake with PyMuPDF: validate, classify each page (text / image / mixed / unreadable), render images.

Scanned, text-based and mixed documents are handled per page. Raw page text stays local (quote verification);
only redacted text and page images are offered to a provider.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import fitz

MAX_BYTES = 25 * 1024 * 1024
MAX_PAGES = 40
TEXT_MIN_CHARS = 200          # fewer non-space characters than this -> treat page as scanned
IMAGE_COVERAGE_MIXED = 0.5    # text page that is also mostly image -> send both
RENDER_DPI = 150
MAX_RENDER_PX = 2000


class InvalidDocument(ValueError):
    """The upload cannot be processed as a PDF policy document."""


@dataclass
class Page:
    number: int                       # 1-based
    kind: str                         # text | image | mixed | unreadable
    text: str = ""                    # raw text layer (local only)
    text_chars: int = 0
    image_coverage: float = 0.0
    png: bytes | None = None                # rendered image; replaced by the redacted image before sending
    error: str | None = None
    ocr_text: str = ""                      # local OCR text of scanned pages (never sent; quote checks)
    redactions: int = 0
    erased_px: int = 0
    triage_hits: list[str] = field(default_factory=list)
    lines: list = field(default_factory=list)     # positioned text lines (text layer and/or OCR), local only


@dataclass
class Document:
    name: str
    sha256: str
    pages: list[Page] = field(default_factory=list)
    names: list[str] = field(default_factory=list)    # names found in the document (local only)

    @property
    def page_count(self) -> int:
        return len(self.pages)


def _coverage(page) -> float:
    area = page.rect.width * page.rect.height or 1
    covered = 0.0
    for info in page.get_image_info():
        r = fitz.Rect(info["bbox"]) & page.rect
        covered += max(r.width, 0) * max(r.height, 0)
    return min(covered / area, 1.0)


def _render(page) -> bytes:
    zoom = min(RENDER_DPI / 72, MAX_RENDER_PX / max(page.rect.width, page.rect.height))
    return page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).tobytes("png")


def _text_lines(page) -> list:
    """Text-layer lines with their boxes (PDF points), for label-value association checks."""
    from .localocr import OcrLine
    out = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line.get("spans", [])).strip()
            if text:
                x0, y0, x1, y1 = line["bbox"]
                out.append(OcrLine(text, x0, y0, x1, y1))
    out.sort(key=lambda l: (round(l.y0 / 4), l.x0))
    return out


def load_pdf(data: bytes, name: str) -> Document:
    if not data:
        raise InvalidDocument("empty upload")
    if len(data) > MAX_BYTES:
        raise InvalidDocument(f"file larger than {MAX_BYTES // (1024 * 1024)} MB")
    if b"%PDF-" not in data[:1024]:
        raise InvalidDocument("not a PDF file")
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as e:  # PyMuPDF raises several types for corrupt files
        raise InvalidDocument(f"unreadable PDF ({type(e).__name__})") from None
    try:
        if doc.needs_pass:
            raise InvalidDocument("password-protected PDF")
        if doc.page_count == 0:
            raise InvalidDocument("PDF has no pages")
        if doc.page_count > MAX_PAGES:
            raise InvalidDocument(f"PDF has {doc.page_count} pages; limit is {MAX_PAGES}")
        out = Document(name=name, sha256=hashlib.sha256(data).hexdigest())
        for i in range(doc.page_count):
            out.pages.append(_page(doc, i))
        if all(p.kind == "unreadable" for p in out.pages):
            raise InvalidDocument("no readable pages")
        return out
    finally:
        doc.close()
        fitz.TOOLS.store_shrink(100)    # MuPDF keeps decoded page resources cached (~100 MB for 15 scans)


def _page(doc, i: int) -> Page:
    try:
        page = doc[i]
        text = page.get_text("text", sort=True)
        chars = sum(1 for c in text if not c.isspace())
        garbled = chars and text.count("�") / chars > 0.05     # broken font mapping
        cov = _coverage(page)
        if chars < TEXT_MIN_CHARS:
            kind = "image"
        elif garbled or cov >= IMAGE_COVERAGE_MIXED:
            kind = "mixed"
        else:
            kind = "text"
        png = _render(page) if kind != "text" else None
        lines = _text_lines(page) if kind != "image" else []
        return Page(number=i + 1, kind=kind, text=text, text_chars=chars, image_coverage=round(cov, 3), png=png,
                    lines=lines)
    except Exception as e:
        return Page(number=i + 1, kind="unreadable", error=type(e).__name__)
