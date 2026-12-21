from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    routes_admin,
    routes_approvals,
    routes_auth,
    routes_connectors,
    routes_runs,
    routes_stream,
    routes_webhooks,
)
from app.core.config import get_settings
from app.core.db import Base, get_engine, get_session_factory
from app.core.rate_limit import api_rate_limit_middleware
from app.core.redis_client import ensure_redis_available, get_redis, is_kill_switch_enabled
from app.core.seed import seed_initial_data
from app.tools.connectors.catalog_data import register_all_connectors


@asynccontextmanager
async def lifespan(_app: FastAPI):
    register_all_connectors()
    settings = get_settings()
    if settings.database_url.startswith("sqlite"):
        engine = get_engine()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    await ensure_redis_available()
    factory = get_session_factory()
    try:
        async with factory() as db:
            await seed_initial_data(db)
    except Exception:
        # Tables may not exist yet before Alembic runs in standalone script invocations
        pass
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Multi Agent Ops Crew Control Plane",
        version="1.1.0",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def rate_limit_middleware(request: Request, call_next) -> Response:
        return await api_rate_limit_middleware(request, call_next)

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        if settings.app_env == "production":
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return response

    # Register CORS outermost so 429 rate-limit and error responses still carry CORS headers
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Signature-256", "X-Timestamp"],
    )

    @app.get("/api/v1/health", tags=["health"])
    async def healthcheck() -> dict[str, object]:
        redis_ok = False
        try:
            redis_ok = bool(await get_redis().ping())
        except Exception:
            redis_ok = False
        return {
            "status": "ok",
            "version": "1.1.0",
            "redis": redis_ok,
            "kill_switch": await is_kill_switch_enabled(),
        }

    app.include_router(routes_auth.router)
    app.include_router(routes_runs.router)
    app.include_router(routes_stream.router)
    app.include_router(routes_approvals.router)
    app.include_router(routes_webhooks.router)
    app.include_router(routes_admin.router)
    app.include_router(routes_connectors.router)
    return app


app = create_app()
