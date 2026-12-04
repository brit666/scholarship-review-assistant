"""Text normalisation shared by redaction, rules and validation: Unicode NFC and Bangla digits to ASCII."""

from __future__ import annotations

import re
import unicodedata

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def normalize(text: str) -> str:
    return unicodedata.normalize("NFC", text).translate(_BN_DIGITS)


def squash(text: str) -> str:
    """Comparison form: normalised, lower-cased, whitespace collapsed."""
    return re.sub(r"\s+", " ", normalize(text)).strip().lower()
