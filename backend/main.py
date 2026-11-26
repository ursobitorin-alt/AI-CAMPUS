"""FastAPI application entrypoint serving both API and authenticated HTML pages."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from backend import config
from backend.auth import PageAuthRedirect
from backend.database import init_db
from backend.routes import admin_routes, auth_routes, page_routes, safeguarding_routes, ticket_routes
from backend.seed import seed_database


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize SQLite schema and seed demo data idempotently on startup."""
    init_db()
    seed_database()
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app = FastAPI(
        title="College Issue Reporting Portal",
        version="1.0.0",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(PageAuthRedirect)
    async def page_auth_redirect_handler(_request: Request, exc: PageAuthRedirect) -> RedirectResponse:
        return RedirectResponse(url=exc.target, status_code=status.HTTP_302_FOUND)

    app.mount("/css", StaticFiles(directory=str(config.FRONTEND_DIR / "css")), name="css")
    app.mount("/js", StaticFiles(directory=str(config.FRONTEND_DIR / "js")), name="js")

    app.include_router(auth_routes.router)
    app.include_router(page_routes.router)
    app.include_router(ticket_routes.router)
    app.include_router(admin_routes.router)
    app.include_router(safeguarding_routes.router)

    @app.get("/api/health")
    def health() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    return app


app = create_app()
