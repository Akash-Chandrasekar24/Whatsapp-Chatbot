import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from app.agent.runtime import AgentRuntime
from app.api.routes.admin import STATIC_DIR
from app.api.routes.admin import router as admin_router
from app.api.routes.health import router as health_router
from app.api.routes.microsoft_auth import router as microsoft_auth_router
from app.api.routes.whatsapp_webhook import router as whatsapp_webhook_router
from app.core.config import settings
from app.core.logging import setup_logging
from app.core.startup_checks import assert_safe_config
from app.db.session import check_database_connection, engine
from app.services import briefing_service, mcp_audit_service, monitor_service

setup_logging(settings.log_level)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info("Starting application (environment=%s)", settings.app_env)
    assert_safe_config()  # unsafe settings stop the start-up
    await check_database_connection()  # fail fast if the Neon database is not reachable
    logger.info("Database connection OK")
    app.state.runtime = await AgentRuntime.create()
    purge_task = asyncio.create_task(mcp_audit_service.purge_loop())  # drops MCP audit rows past retention
    monitor_task = asyncio.create_task(monitor_service.monitor_loop())  # health probes + request counters
    await briefing_service.ensure_table()
    briefing_task = asyncio.create_task(briefing_service.briefing_loop(app.state.runtime)) if settings.briefing_enabled else None
    if settings.admin_password is None:
        logger.info("Admin dashboard is off (set ADMIN_PASSWORD to turn it on at /admin)")

    yield

    purge_task.cancel()
    monitor_task.cancel()
    if briefing_task:
        briefing_task.cancel()
    await monitor_service.flush_stats()
    await app.state.runtime.close()
    await engine.dispose()
    logger.info("Application shutdown complete")


class RequestStats:
    """Counts every request that reaches a route (how many, how many failed, how long). Memory only; no I/O per request."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started, status_code = time.perf_counter(), [500]

        async def capture(message) -> None:
            if message["type"] == "http.response.start":
                status_code[0] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            path = getattr(scope.get("route"), "path", None)  # the route's pattern, so ids do not make new rows
            if path and not path.startswith("/admin"):
                monitor_service.record_http(
                    f"{scope['method']} {path}", status_code[0], int((time.perf_counter() - started) * 1000)
                )


# No public /docs, /redoc or /openapi.json: they would show anyone who finds the URL every endpoint.
app = FastAPI(title="AI Chief of Staff API", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(RequestStats)

ADMIN_CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'self'"


@app.middleware("http")
async def admin_security_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/admin"):
        response.headers["Content-Security-Policy"] = ADMIN_CSP
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
    return response


app.include_router(health_router)
app.include_router(microsoft_auth_router)
app.include_router(whatsapp_webhook_router)
app.include_router(admin_router)
app.mount("/admin/assets", StaticFiles(directory=STATIC_DIR), name="admin-assets")
