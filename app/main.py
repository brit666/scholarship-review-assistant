"""FastAPI app factory (CLAUDE.md sections 8 and 13)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.v1.routes import router
from app.config import get_settings
from app.db import get_engine
from app.domain.state_machine import InvalidTransition
from app.errors import AppError, translate_db_error

log = logging.getLogger("app")


def create_app() -> FastAPI:
    settings = get_settings()
    origins = settings.cors_origins
    if "*" in origins:
        raise RuntimeError("FRONTEND_ORIGINS must list exact origins; a wildcard is never allowed.")

    app = FastAPI(title="Scholarship Review Assistant", docs_url=None, redoc_url=None)

    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,  # bearer tokens, no cookies
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
            max_age=600,
        )
    if settings.allowed_hosts.strip() != "*":
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=[h.strip() for h in settings.allowed_hosts.split(",")])

    @app.middleware("http")
    async def request_context(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request.state.request_id = uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse({"error": exc.code, "message": exc.message, **exc.extra}, status_code=exc.status)

    @app.exception_handler(InvalidTransition)
    async def invalid_transition(_: Request, exc: InvalidTransition) -> JSONResponse:
        return JSONResponse(
            {"error": "invalid_transition", "message": str(exc), "current": exc.current, "target": exc.target},
            status_code=409,
        )

    @app.exception_handler(DBAPIError)
    async def db_error(_: Request, exc: DBAPIError) -> JSONResponse:
        mapped = translate_db_error(exc)
        if mapped is None:
            log.error("unhandled database error: %s", type(exc.orig).__name__)  # never log statement parameters
            return JSONResponse({"error": "internal_error", "message": "Internal error."}, status_code=500)
        return JSONResponse({"error": mapped.code, "message": mapped.message, **mapped.extra}, status_code=mapped.status)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse({"status": "database_unavailable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    app.include_router(router)
    return app
