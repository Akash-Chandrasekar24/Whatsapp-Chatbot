"""Watches the application: probes each component on a schedule and counts HTTP requests.

The results are stored in the database, so uptime, downtime and request numbers survive a restart. The admin dashboard
reads them; nothing here changes how a message is answered.
"""

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import delete, func, text
from sqlalchemy.dialects.postgresql import insert

from app.core.config import settings
from app.db.session import SessionLocal, engine
from app.models import GatewaySample, HealthCheck, HttpStat
from app.services import gateway_service

logger = logging.getLogger(__name__)

STARTED_AT = datetime.now(UTC)
PROBE_TIMEOUT_SECONDS = 4
PURGE_EVERY_SECONDS = 3600

# (minute, "GET /health") -> [count, errors, rejected, total_ms, max_ms], flushed to http_stats every cycle.
_pending: dict[tuple[datetime, str], list[int]] = {}


def record_http(route: str, status_code: int, ms: int) -> None:
    """Count one finished request (called by the request-stats middleware; memory only, so it costs nothing)."""
    minute = datetime.now(UTC).replace(second=0, microsecond=0)
    row = _pending.setdefault((minute, route[:100]), [0, 0, 0, 0, 0])
    row[0] += 1
    row[1] += status_code >= 500
    row[2] += 400 <= status_code < 500
    row[3] += ms
    row[4] = max(row[4], ms)


async def flush_stats() -> None:
    global _pending
    batch, _pending = _pending, {}
    if not batch:
        return
    values = [
        {"minute": m, "route": r, "count": c, "errors": e, "rejected": j, "total_ms": t, "max_ms": x}
        for (m, r), (c, e, j, t, x) in batch.items()
    ]
    statement = insert(HttpStat).values(values)
    statement = statement.on_conflict_do_update(
        index_elements=[HttpStat.minute, HttpStat.route],
        set_={
            "count": HttpStat.count + statement.excluded.count,
            "errors": HttpStat.errors + statement.excluded.errors,
            "rejected": HttpStat.rejected + statement.excluded.rejected,
            "total_ms": HttpStat.total_ms + statement.excluded.total_ms,
            "max_ms": func.greatest(HttpStat.max_ms, statement.excluded.max_ms),
        },
    )
    try:
        async with SessionLocal() as db:
            await db.execute(statement)
            await db.commit()
    except Exception:
        logger.exception("Could not save request counters (%d rows dropped)", len(values))  # ponytail: no retry


def targets() -> dict[str, str]:
    """Outside services worth probing, only the ones this installation uses. Any answer below 500 means 'reachable'."""
    found: dict[str, str] = {}
    if settings.microsoft_mcp_url:
        found["mcp_server"] = settings.microsoft_mcp_url
    if settings.litellm_base_url:
        found["llm_gateway"] = settings.litellm_base_url.rstrip("/").removesuffix("/v1") + "/health/liveliness"
    if settings.decision_router_url:
        found["decision_router"] = settings.decision_router_url
    found["domo_ai"] = settings.domo_base_url
    if settings.whatsapp_access_token:
        found["whatsapp_api"] = settings.whatsapp_base_url
    return found


async def _probe_url(client: httpx.AsyncClient, url: str) -> tuple[bool, int | None, str | None]:
    started = time.perf_counter()
    try:
        response = await client.get(url)
    except Exception as exc:
        return False, None, type(exc).__name__
    ms = int((time.perf_counter() - started) * 1000)
    return response.status_code < 500, ms, None if response.status_code < 500 else f"HTTP {response.status_code}"


async def _probe_database() -> tuple[bool, int | None, str | None]:
    started = time.perf_counter()
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:
        return False, None, type(exc).__name__
    return True, int((time.perf_counter() - started) * 1000), None


async def sample_once(client: httpx.AsyncClient) -> None:
    """Probe everything at the same time and save one row per component, plus the app's own heartbeat."""
    names = ["database", *targets()]
    results = await asyncio.gather(_probe_database(), *(_probe_url(client, u) for u in targets().values()))
    rows = [HealthCheck(component="app", ok=True)]
    rows += [HealthCheck(component=n, ok=ok, latency_ms=ms, detail=detail) for n, (ok, ms, detail) in zip(names, results)]
    async with SessionLocal() as db:
        db.add_all(rows)
        await db.commit()


async def _purge() -> None:
    cutoff = datetime.now(UTC) - timedelta(days=settings.monitor_retention_days)
    async with SessionLocal() as db:
        await db.execute(delete(HealthCheck).where(HealthCheck.created_at < cutoff))
        await db.execute(delete(HttpStat).where(HttpStat.minute < cutoff))
        await db.execute(delete(GatewaySample).where(GatewaySample.created_at < cutoff))
        await db.commit()


async def monitor_loop() -> None:
    """Runs for the life of the app: probe, save counters, and once an hour delete old rows."""
    try:  # the two tables are new: create them here so nobody has to remember to run init_db
        async with engine.begin() as connection:
            for table in (HealthCheck.__table__, HttpStat.__table__, GatewaySample.__table__):
                await connection.run_sync(table.create, checkfirst=True)
    except Exception:
        logger.exception("Could not create the monitoring tables; monitoring is off")
        return
    last_purge = 0.0
    async with httpx.AsyncClient(timeout=PROBE_TIMEOUT_SECONDS, follow_redirects=False) as client:
        while True:
            try:
                await sample_once(client)
                try:
                    await gateway_service.snapshot(client)  # LiteLLM counters, for the dashboard's history
                except Exception as exc:  # the proxy being down is already shown as a failed probe
                    logger.debug("No LiteLLM snapshot: %s", type(exc).__name__)
                await flush_stats()
                if time.monotonic() - last_purge > PURGE_EVERY_SECONDS:
                    await _purge()
                    last_purge = time.monotonic()
            except Exception:
                logger.exception("Monitor cycle failed")
            await asyncio.sleep(settings.monitor_interval_seconds)
