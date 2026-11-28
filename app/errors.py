"""Domain errors mapped to HTTP status codes (CLAUDE.md section 8)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.exc import DBAPIError, IntegrityError


class AppError(Exception):
    status = 400
    code = "error"

    def __init__(self, message: str = "", **extra: Any) -> None:
        super().__init__(message or self.code)
        self.message = message or self.code
        self.extra = extra


class Unauthenticated(AppError):
    status, code = 401, "unauthenticated"


class Forbidden(AppError):
    status, code = 403, "forbidden"


class NotFound(AppError):
    status, code = 404, "not_found"


class Conflict(AppError):
    status, code = 409, "conflict"


class StaleVersion(Conflict):
    code = "stale_version"

    def __init__(self, current_version: int) -> None:
        super().__init__("This record changed; reload it.", current_version=current_version)


class ConflictOfInterest(Conflict):
    code = "conflict_of_interest"


class BudgetExceeded(Conflict):
    code = "budget_exceeded"


class InvalidInput(AppError):
    status, code = 422, "invalid_input"


def translate_db_error(exc: DBAPIError) -> AppError | None:
    """Map our trigger SQLSTATEs and common constraint failures to domain errors."""
    sqlstate = getattr(exc.orig, "sqlstate", None)
    if sqlstate == "CK001":
        return ConflictOfInterest("Reviewer has a declared conflict with this applicant.")
    if sqlstate == "CK002":
        return BudgetExceeded("Approved awards would exceed the scholarship budget.")
    if sqlstate == "CK003":
        return Conflict("This record is immutable.")
    if isinstance(exc, IntegrityError) and sqlstate in ("23505", "23503", "23514"):
        return Conflict("The request conflicts with existing data.")
    return None
