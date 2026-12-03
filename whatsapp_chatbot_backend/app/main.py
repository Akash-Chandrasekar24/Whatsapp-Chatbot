import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.agent.runtime import AgentRuntime
from app.api.routes.health import router as health_router
from app.api.routes.microsoft_auth import router as microsoft_auth_router
from app.api.routes.whatsapp_webhook import router as whatsapp_webhook_router
from app.core.config import settings
from app.core.logging import setup_logging
from app.db.session import check_database_connection, engine
from app.services import mcp_audit_service

setup_logging(settings.log_level)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info("Starting application (environment=%s)", settings.app_env)
    await check_database_connection()  # fail fast if PostgreSQL is not reachable
    logger.info("Database connection OK")
    app.state.runtime = await AgentRuntime.create()
    purge_task = asyncio.create_task(mcp_audit_service.purge_loop())  # drops MCP audit rows past retention

    yield

    purge_task.cancel()
    await app.state.runtime.close()
    await engine.dispose()
    logger.info("Application shutdown complete")


app = FastAPI(title="AI Chief of Staff API", version="0.1.0", lifespan=lifespan)

app.include_router(health_router)
app.include_router(microsoft_auth_router)
app.include_router(whatsapp_webhook_router)
