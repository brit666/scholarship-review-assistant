"""Strip identifiers from text BEFORE any external call (CLAUDE.md 11.4). Output is normalised text with placeholders.

Best-effort pattern redaction, not a guarantee: see docs/LIMITATIONS.md. Only redacted text ever leaves the process.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.ai.textnorm import normalize

_LABELLED_NAME = re.compile(
    r"(?im)\b((?:applicant(?:'s)? name|father'?s name|mother'?s name|guardian(?:'s)? name|full name|name|নাম|পিতার নাম|মাতার নাম)"
    r"\s*[:：]\s*)([^,;\n]+)"
)
_LABELLED_ADDRESS = re.compile(r"(?im)\b((?:permanent address|present address|address|ঠিকানা)\s*[:：]\s*)([^\n]+)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<![\w-])\+?\d{2,4}[-\s.]?\d{3}[-\s.]\d{3,4}(?![\w-])")
_LONG_DIGITS = re.compile(r"(?<![\d-])\d(?:[ -]?\d){8,}(?![\d-])")  # 9+ digits: national ID, account numbers
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


@dataclass
class Redacted:
    text: str
    counts: dict[str, int] = field(default_factory=dict)


def redact(text: str) -> Redacted:
    out = normalize(text)
    counts: dict[str, int] = {}

    def sub(pattern: re.Pattern[str], repl: str, kind: str, keep_label: bool = False) -> None:
        nonlocal out
        n = 0

        def f(m: re.Match[str]) -> str:
            nonlocal n
            n += 1
            return (m.group(1) + repl) if keep_label else repl

        out = pattern.sub(f, out)
        if n:
            counts[kind] = counts.get(kind, 0) + n

    sub(_LABELLED_NAME, "[NAME]", "name", keep_label=True)
    sub(_LABELLED_ADDRESS, "[ADDRESS]", "address", keep_label=True)
    sub(_EMAIL, "[EMAIL]", "email")
    # protect ISO dates from the phone/number patterns
    dates: list[str] = []

    def stash(m: re.Match[str]) -> str:
        dates.append(m.group(0))
        return f"\x00{len(dates) - 1}\x00"

    out = _ISO_DATE.sub(stash, out)
    sub(_PHONE, "[PHONE]", "phone")
    sub(_LONG_DIGITS, "[ID_NUMBER]", "id_number")
    out = re.sub(r"\x00(\d+)\x00", lambda m: dates[int(m.group(1))], out)
    return Redacted(out, counts)
