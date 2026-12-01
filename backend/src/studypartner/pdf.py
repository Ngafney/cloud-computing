"""PDF handling with PyMuPDF: validate, extract text, render pages, judge complexity.

Uploaded PDFs are untrusted input. Nothing here executes document content;
rendering is bounded by `max_px`, and page counts and sizes are checked first.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Tuple

import pymupdf

from .errors import PdfError

try:  # keep MuPDF's own warnings out of the logs
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
except Exception:  # pragma: no cover - cosmetic only
    pass

# Heuristic thresholds for hybrid mode. They are deliberately simple and are
# meant to be tuned from the experiment in SPEC.md section 13.
MIN_IMAGE_AREA_FRACTION = 0.04    # ignore logos and small decorations
MANY_DRAWINGS = 12                # vector paths; templates usually have only a few
LOW_TEXT_CHARS = 60
MATH_RATIO = 0.04
MATH_MIN_SYMBOLS = 4
GARBLED_RATIO = 0.05
MAX_DRAWINGS_FOR_TABLE_SEARCH = 2000

_MATH_ASCII = set("=^<>|~")
_MATH_OTHER = set("±×÷√∞≈≠≤≥∂∇∏∑∫·°′″")
_WHITESPACE_RE = re.compile(r"[ \t  -​]+")


@dataclass(frozen=True)
class Complexity:
    """How visually complex a slide looks, and why."""
    score: int
    reasons: Tuple[str, ...]
    signals: Dict[str, Any] = field(default_factory=dict)

    def needs_multimodal(self, threshold: int) -> bool:
        return self.score >= threshold


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def open_pdf(data: bytes) -> "pymupdf.Document":
    """Open PDF bytes. Raises PdfError with a message that is safe to show the student."""
    if not data or b"%PDF-" not in data[:1024]:
        raise PdfError("This file doesn't look like a PDF. Export your slides as a PDF and upload it again.")
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise PdfError("We couldn't open this PDF. It may be damaged. Try exporting it again.") from exc
    if document.needs_pass:
        document.close()
        raise PdfError("This PDF is password-protected. Remove the password and upload it again.")
    if document.page_count < 1:
        document.close()
        raise PdfError("This PDF has no pages.")
    return document


def validate_pdf(data: bytes, max_bytes: int, max_slides: int) -> "pymupdf.Document":
    """Check size, readability and page count; return the opened document."""
    if len(data) > max_bytes:
        raise PdfError(
            f"This PDF is larger than the {max_bytes // (1024 * 1024)} MB limit. "
            "Compress it or split it into smaller parts."
        )
    document = open_pdf(data)
    if document.page_count > max_slides:
        pages = document.page_count
        document.close()
        raise PdfError(
            f"This PDF has {pages} pages; the limit is {max_slides} slides per lecture. "
            "Split it into smaller parts and upload each one."
        )
    return document


def extract_text(page: "pymupdf.Page") -> str:
    """Plain text of a page with tidy whitespace."""
    try:
        raw = page.get_text("text") or ""
    except Exception:
        return ""
    lines = []
    blank = False
    for line in raw.replace("\x00", "").splitlines():
        line = _WHITESPACE_RE.sub(" ", line).strip()
        if line:
            lines.append(line)
            blank = False
        elif lines and not blank:
            lines.append("")
            blank = True
    return "\n".join(lines).strip()


def render_page_jpeg(page: "pymupdf.Page", max_px: int = 1024, quality: int = 80) -> bytes:
    """Render a page to JPEG so that its longest side is at most `max_px` pixels."""
    rect = page.rect
    longest = max(rect.width, rect.height, 1.0)
    zoom = max_px / longest
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
    if max(pixmap.width, pixmap.height) > max_px:  # rounding pushed it one pixel over
        zoom *= max_px / (max(pixmap.width, pixmap.height) + 1)
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
    return pixmap.tobytes("jpeg", jpg_quality=quality)


def _is_math_char(char: str) -> bool:
    code = ord(char)
    return (
        char in _MATH_ASCII or char in _MATH_OTHER
        or 0x0391 <= code <= 0x03C9        # Greek letters
        or 0x2070 <= code <= 0x209F        # superscripts and subscripts
        or 0x2190 <= code <= 0x21FF        # arrows
        or 0x2200 <= code <= 0x22FF        # mathematical operators
        or 0x27C0 <= code <= 0x27EF or 0x2980 <= code <= 0x2AFF
        or 0x1D400 <= code <= 0x1D7FF      # mathematical alphanumerics
    )


def _is_garbled_char(char: str) -> bool:
    code = ord(char)
    return (
        code == 0xFFFD                     # replacement character
        or 0xE000 <= code <= 0xF8FF        # private use: font without a Unicode map
        or (code < 0x20 and char not in "\n\t\r")
    )


def analyse_text(text: str) -> Dict[str, Any]:
    """Text-only signals: length, math density and garbled extraction."""
    chars = [c for c in text if not c.isspace()]
    total = len(chars)
    math = sum(1 for c in chars if _is_math_char(c))
    garbled = sum(1 for c in chars if _is_garbled_char(c)) + 5 * text.count("(cid:")
    return {
        "text_chars": total,
        "math_symbols": math,
        "math_ratio": round(math / total, 4) if total else 0.0,
        "garbled_ratio": round(min(1.0, garbled / total), 4) if total else 0.0,
    }


def analyse_page(page: "pymupdf.Page", text: str) -> Complexity:
    """Score how much a slide depends on visuals (used by hybrid mode).

    Each signal adds to the score; a score at or above the configured threshold
    (default 2) sends the slide to the multimodal model. The reasons are short
    labels that are safe to log (they never contain slide text).
    """
    signals = analyse_text(text)
    reasons = []
    score = 0

    page_area = max(1.0, abs(page.rect.width * page.rect.height))
    large_images = 0
    try:
        for info in page.get_image_info():
            x0, y0, x1, y1 = info.get("bbox", (0, 0, 0, 0))
            if abs((x1 - x0) * (y1 - y0)) / page_area >= MIN_IMAGE_AREA_FRACTION:
                large_images += 1
    except Exception:
        pass
    signals["large_images"] = large_images
    if large_images:
        score += 2
        reasons.append("embedded image")

    try:
        drawings = len(page.get_cdrawings())
    except Exception:
        drawings = 0
    signals["drawings"] = drawings
    if drawings >= MANY_DRAWINGS:
        score += 2
        reasons.append("vector drawings")

    tables = 0
    if drawings <= MAX_DRAWINGS_FOR_TABLE_SEARCH:
        try:
            tables = sum(1 for t in page.find_tables().tables if t.row_count >= 2 and t.col_count >= 2)
        except Exception:
            tables = 0
    signals["tables"] = tables
    if tables:
        score += 2
        reasons.append("table")

    if signals["math_symbols"] >= MATH_MIN_SYMBOLS and signals["math_ratio"] >= MATH_RATIO:
        score += 2
        reasons.append("math notation")

    if signals["garbled_ratio"] >= GARBLED_RATIO:
        score += 2
        reasons.append("garbled text extraction")

    if signals["text_chars"] == 0:
        score += 2
        reasons.append("no extractable text")
    elif signals["text_chars"] < LOW_TEXT_CHARS:
        score += 1
        reasons.append("low text density")

    return Complexity(score=score, reasons=tuple(reasons), signals=signals)
