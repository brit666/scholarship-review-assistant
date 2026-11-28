"""Explicit transition tables (CLAUDE.md section 7). Anything not listed raises InvalidTransition (-> 409)."""

from __future__ import annotations

import threading
from typing import Final


class InvalidTransition(Exception):
    def __init__(self, machine: str, current: str, target: str) -> None:
        super().__init__(f"{machine}: transition {current} -> {target} is not allowed")
        self.machine = machine
        self.current = current
        self.target = target


APPLICATION_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "submitted": frozenset({"validated"}),
    "validated": frozenset({"eligible", "ineligible"}),
    "ineligible": frozenset(),
    "eligible": frozenset({"assigned"}),
    "assigned": frozenset({"under_review"}),
    "under_review": frozenset({"reviewed"}),
    "reviewed": frozenset({"proposed"}),
    "proposed": frozenset({"approved", "rejected"}),
    "rejected": frozenset({"appealed"}),
    "appealed": frozenset({"approved", "rejected_final"}),
    "rejected_final": frozenset(),
    "approved": frozenset({"published"}),
    "published": frozenset(),
}

JOB_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "queued": frozenset({"running"}),
    "running": frozenset({"succeeded", "failed", "queued"}),  # running -> queued = retry after a transient error
    "succeeded": frozenset(),
    "failed": frozenset(),
}

PLAN_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "proposed": frozenset({"approved", "rejected"}),
    "approved": frozenset(),
    "rejected": frozenset(),
}

# Counter for the "invalid-transition count" evaluation measure. In-process only (see docs/LIMITATIONS.md).
_lock = threading.Lock()
_invalid_count = 0


def invalid_transition_count() -> int:
    return _invalid_count


def _check(machine: str, table: dict[str, frozenset[str]], current: str, target: str) -> None:
    global _invalid_count
    if target not in table.get(current, frozenset()):
        with _lock:
            _invalid_count += 1
        raise InvalidTransition(machine, current, target)


def check_application_transition(current: str, target: str) -> None:
    _check("application", APPLICATION_TRANSITIONS, current, target)


def check_job_transition(current: str, target: str) -> None:
    _check("job", JOB_TRANSITIONS, current, target)


def check_plan_transition(current: str, target: str) -> None:
    _check("award_plan", PLAN_TRANSITIONS, current, target)
