"""Authentication + role dependency for every route (authenticate -> authorize role)."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.errors import Forbidden, Unauthenticated
from app.security.auth import Principal, authenticate

_bearer = HTTPBearer(auto_error=False)

ROLES = ("admin", "committee", "reviewer", "applicant")


def current_principal(
    request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer)
) -> Principal:
    if creds is None or creds.scheme.lower() != "bearer":
        raise Unauthenticated("Missing bearer token.")
    principal = authenticate(creds.credentials)
    request.state.principal = principal
    return principal


def require(*roles: str) -> Callable[..., Principal]:
    unknown = set(roles) - set(ROLES)
    if unknown:
        raise ValueError(f"unknown roles {unknown}")

    def dep(principal: Principal = Depends(current_principal)) -> Principal:
        if principal.role not in roles:
            raise Forbidden("Your role may not perform this action.")
        return principal

    return dep
