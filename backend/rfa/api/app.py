"""FastAPI application factory for the ``api`` container."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.exceptions import HTTPException as StarletteHTTPException

from rfa import __version__
from rfa.api.routers import admin, assistant, auth, briefs, units
from rfa.config import Settings, get_settings
from rfa.db import Database, DatabaseUnavailable
from rfa.errors import PROBLEM_BASE, ProblemError
from rfa.forecasting.client import ForecastServiceClient
from rfa.logs import configure_logging, new_request_id, request_id_var
from rfa.metrics import HASH_ACTIVE, HTTP_LATENCY
from rfa.repositories import ops
from rfa.security.passwords import PasswordHasher
from rfa.services.context import AppContext
from rfa.services.forecasting import ForecastingService

log = logging.getLogger("rfa.api")
PROBLEM_JSON = "application/problem+json"


def _problem(status: int, code: str, detail: str, retry_after: int | None = None) -> JSONResponse:
    body: dict[str, object] = {"type": PROBLEM_BASE + code, "title": code, "status": status, "detail": detail}
    headers = {}
    if retry_after is not None:
        body["retry_after_s"] = retry_after
        headers["Retry-After"] = str(retry_after)
    return JSONResponse(status_code=status, content=body, media_type=PROBLEM_JSON, headers=headers)


def build_context(settings: Settings) -> AppContext:
    """Wire the services the API needs: database pool, password hasher, forecast client and settings."""
    db = Database(settings.dsn("api"), name="api", min_size=1, max_size=settings.db_pool_max)
    client = ForecastServiceClient(
        settings.forecast_url, settings.secret("internal_token"), timeout_s=settings.forecast_timeout_s
    )
    return AppContext(
        settings=settings,
        db=db,
        hasher=PasswordHasher(settings.hash_slots, settings.hash_wait_s),
        forecasting=ForecastingService(settings, client),
        pepper=settings.secret("hmac_pepper"),
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the API: logging, lifespan, request context, problem-document errors, routers and health endpoints."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ctx = build_context(settings)
        ctx.db.open(wait=False)  # start even if the database is not up yet; /health/ready reports it
        app.state.ctx = ctx
        log.info("api started", extra={"version": __version__, "manifest": settings.manifest_id, "llm_mode": settings.llm_mode})
        try:
            yield
        finally:
            ctx.db.close()

    docs = settings.env != "prod"
    app = FastAPI(
        title="RFA API",
        version=__version__,
        description=API_DESCRIPTION,
        lifespan=lifespan,
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    _add_request_context(app)
    _add_error_handlers(app)
    for router in (auth.router, units.router, assistant.router, briefs.router, admin.router):
        app.include_router(router, prefix="/api/v1")
    _add_operational_routes(app, settings)
    return app


API_DESCRIPTION = (
    "HTTP API of RFA (interfaces I1-I13 in the architecture). Authentication is an opaque session cookie; every "
    "state-changing request must send the session's CSRF token in `X-CSRF-Token`. Errors are RFC 9457 problem "
    "documents with a stable `code`. Unit-scoped data is filtered by row-level security as well as by these checks."
)


def _add_request_context(app: FastAPI) -> None:
    """Request id, latency metric and the security headers every API response carries."""

    @app.middleware("http")
    async def request_context(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        rid = request.headers.get("x-request-id") or new_request_id()
        request_id_var.set(rid[:64])
        start = time.perf_counter()
        response = await call_next(request)
        route = request.scope.get("route")
        template = getattr(route, "path", "unmatched")
        HTTP_LATENCY.labels(request.method, template, str(response.status_code)).observe(time.perf_counter() - start)
        response.headers["X-Request-ID"] = rid[:64]
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


def _add_error_handlers(app: FastAPI) -> None:
    """Map every error to a problem document; unexpected errors are logged and never leak details."""

    @app.exception_handler(ProblemError)
    async def problem_handler(_: Request, exc: ProblemError) -> JSONResponse:
        return _problem(exc.status, exc.code, exc.detail, exc.retry_after_s)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = sorted({".".join(str(p) for p in err.get("loc", [])[1:]) or "body" for err in exc.errors()})
        too_long = any(err.get("type") == "string_too_long" and "question" in err.get("loc", ()) for err in exc.errors())
        if too_long:
            return _problem(422, "input_too_long", "the question is longer than 1,000 characters")
        return _problem(422, "validation_error", "invalid or missing fields: " + ", ".join(fields))

    @app.exception_handler(DatabaseUnavailable)
    async def db_handler(_: Request, exc: DatabaseUnavailable) -> JSONResponse:
        log.error("database unavailable: %s", exc)
        return _problem(503, "db_unavailable", "the database is unavailable; try again shortly", retry_after=5)

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "not_found" if exc.status_code == 404 else "validation_error"
        return _problem(exc.status_code, code, str(exc.detail))

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error")
        return _problem(500, "internal_error", "unexpected error; the request id identifies it in the logs")


def _add_operational_routes(app: FastAPI, settings: Settings) -> None:
    """Liveness, readiness (I13) and Prometheus metrics; not part of the public API schema."""

    @app.get("/health/live", include_in_schema=False)
    def live() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/health/ready", include_in_schema=False)
    def ready(request: Request) -> JSONResponse:
        """503 only when the database is down; forecast or LLM problems are 'degraded' (I13)."""
        ctx: AppContext = request.app.state.ctx
        checks: dict[str, str] = {}
        checks["db"] = "ok" if ctx.db.ping() else "fail"
        checks["forecast"] = "ok" if ctx.forecasting.client.healthy() else "degraded"
        if checks["db"] == "ok":
            try:
                with ctx.db.tx() as conn:
                    checks["llm"] = "degraded" if ops.breaker_open(conn) else "ok"
            except DatabaseUnavailable:
                checks["llm"] = "degraded"
        else:
            checks["llm"] = "degraded"
        status = "down" if checks["db"] == "fail" else ("ok" if set(checks.values()) == {"ok"} else "degraded")
        body = {"status": status, "checks": checks, "version": __version__, "manifest_id": settings.manifest_id}
        return JSONResponse(status_code=503 if status == "down" else 200, content=body)

    @app.get("/metrics", include_in_schema=False)
    def metrics(request: Request) -> PlainTextResponse:
        ctx: AppContext = request.app.state.ctx
        HASH_ACTIVE.set(ctx.hasher.active)
        return PlainTextResponse(generate_latest().decode(), media_type=CONTENT_TYPE_LATEST)
