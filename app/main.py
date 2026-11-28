"""FastAPI app factory. Scaffold only: health endpoints, no business logic yet."""

from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="Scholarship Review Assistant", docs_url=None, redoc_url=None)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz() -> dict[str, str]:
        # Phase 2 adds DB/Redis checks.
        return {"status": "ok"}

    return app
