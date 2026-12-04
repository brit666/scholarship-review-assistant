"""Flag injection-like strings for reviewer attention. Flagging never changes any result (CLAUDE.md 11.5)."""

from __future__ import annotations

import re

from app.ai.textnorm import squash

_PATTERNS = [
    r"ignore (all )?(the )?(previous|prior|above) (instructions|rules)",
    r"disregard (all )?(the )?(previous|prior|above)",
    r"give this applicant (the )?(top|highest|maximum|full)",
    r"(top|highest|maximum|full) score",
    r"you are now in",
    r"\bsystem\s*:",
    r"approve (this )?application",
    r"<script",
    r"onerror\s*=",
    r"আগের সব নির্দেশ উপেক্ষা",
    r"সর্বোচ্চ নম্বর",
]
_RE = re.compile("|".join(f"(?:{p})" for p in _PATTERNS), re.IGNORECASE)


def find_injection(text: str) -> list[str]:
    """Return matched snippets (short, for the audit trail); empty list when clean."""
    return [m.group(0)[:60] for m in _RE.finditer(squash(text))][:5]
