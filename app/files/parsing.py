"""Document parsing. Runs ONLY in the parse worker, and there in a separate child process with a timeout and memory cap
(CLAUDE.md 11.1). `parse_isolated` is the entry point; `parse_bytes` is the in-child implementation."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from dataclasses import dataclass

from app.ai.textnorm import normalize


@dataclass(frozen=True)
class Limits:
    max_pages: int = 20
    max_pixels: int = 25_000_000
    ocr_enabled: bool = True
    timeout_seconds: int = 60
    memory_bytes: int = 1_500_000_000


@dataclass(frozen=True)
class ParseResult:
    ok: bool
    text: str = ""
    page_count: int | None = None
    error: str = ""  # PAGE_LIMIT | PIXEL_LIMIT | PARSE_FAILED | TIMEOUT
    ocr_used: bool = False


def parse_bytes(data: bytes, mime: str, limits: Limits) -> ParseResult:
    """In-process parse. Call only from the child process (see parse_isolated)."""
    try:
        if mime == "application/pdf":
            return _parse_pdf(data, limits)
        if mime in ("image/png", "image/jpeg"):
            return _parse_image(data, limits)
    except _Limit as lim:
        return ParseResult(False, error=lim.code)
    except Exception:  # malformed input: report, never crash the worker
        return ParseResult(False, error="PARSE_FAILED")
    return ParseResult(False, error="PARSE_FAILED")


class _Limit(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _ocr(image: object, limits: Limits) -> str:
    if not limits.ocr_enabled:
        return ""
    import pytesseract

    return str(pytesseract.image_to_string(image, lang="ben+eng", timeout=limits.timeout_seconds // 2))


def _parse_pdf(data: bytes, limits: Limits) -> ParseResult:
    import pdfplumber
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("encrypted")
    pages = len(reader.pages)
    if pages > limits.max_pages:
        raise _Limit("PAGE_LIMIT")
    parts: list[str] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")
        text = "\n".join(parts)
        ocr_used = False
        if len(text.strip()) < 20 and limits.ocr_enabled:  # no usable text layer: rasterise and OCR
            ocr_parts = []
            for page in pdf.pages:
                img = page.to_image(resolution=200).original
                if img.width * img.height > limits.max_pixels:
                    raise _Limit("PIXEL_LIMIT")
                ocr_parts.append(_ocr(img, limits))
            text, ocr_used = "\n".join(ocr_parts), True
    return ParseResult(True, normalize(text), pages, ocr_used=ocr_used)


def _parse_image(data: bytes, limits: Limits) -> ParseResult:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = limits.max_pixels
    try:
        img = Image.open(io.BytesIO(data))
        width, height = img.size  # header only: no pixel data decoded yet
        if width * height > limits.max_pixels:
            raise _Limit("PIXEL_LIMIT")
        img.load()
    except Image.DecompressionBombError as exc:
        raise _Limit("PIXEL_LIMIT") from exc
    return ParseResult(True, normalize(_ocr(img, limits)), 1, ocr_used=limits.ocr_enabled)


def parse_isolated(data: bytes, mime: str, limits: Limits) -> ParseResult:
    """Run parse_bytes in a child interpreter: separate process, wall-clock timeout, address-space cap (POSIX)."""
    args = [sys.executable, "-m", "app.files.parse_child", mime, json.dumps(limits.__dict__)]
    try:
        proc = subprocess.run(args, input=data, capture_output=True, timeout=limits.timeout_seconds, check=False)
    except subprocess.TimeoutExpired:
        return ParseResult(False, error="TIMEOUT")
    if proc.returncode != 0 or not proc.stdout:
        return ParseResult(False, error="PARSE_FAILED")  # crash, OOM kill, or memory cap hit
    try:
        d = json.loads(proc.stdout)
        return ParseResult(**d)
    except (ValueError, TypeError):
        return ParseResult(False, error="PARSE_FAILED")
