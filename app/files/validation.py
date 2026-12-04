"""Upload validation that is safe to run in the API process: size and magic bytes only.

Page counts, pixel limits and anything else that needs a real parser run in the isolated parse worker
(CLAUDE.md 11.1). The client-supplied filename and MIME type are never trusted or stored.
"""

from __future__ import annotations

from app.errors import InvalidInput

ALLOWED_MIME = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg"}


def sniff_mime(data: bytes) -> str:
    import magic  # libmagic

    return str(magic.from_buffer(data[:4096], mime=True))


def validate_upload(data: bytes, max_bytes: int) -> str:
    """Return the sniffed MIME type, or raise InvalidInput (422)."""
    if not data:
        raise InvalidInput("The file is empty.")
    if len(data) > max_bytes:
        raise InvalidInput(f"The file is larger than the {max_bytes} byte limit.")
    mime = sniff_mime(data)
    if mime not in ALLOWED_MIME:
        raise InvalidInput("Only PDF, PNG and JPG files are accepted (checked by content, not by file name).")
    return mime


def scan_hook(data: bytes) -> bool:  # pragma: no cover - interface only
    """Optional malware scan (ClamAV) behind a flag. Return False to reject. Not enabled in this build."""
    return True
