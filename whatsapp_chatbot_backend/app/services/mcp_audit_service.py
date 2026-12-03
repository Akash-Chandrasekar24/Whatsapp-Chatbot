import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete

from app.core.audit_context import audit_scope, request_id
from app.core.config import settings
from app.core.logging import mask_sensitive
from app.db.session import SessionLocal
from app.models import McpEvent

logger = logging.getLogger(__name__)

MAX_TEXT_CHARS = 500  # longer text values (an email body, say) are cut before they are stored
PURGE_EVERY_SECONDS = 24 * 3600


async def record(
    *,
    tool: str,
    started_at: datetime,
    duration_ms: int,
    arguments: dict[str, Any] | None = None,
    result: str | None = None,
    items: int | None = None,
    error: BaseException | None = None,
    action_id: int | None = None,
    listing: bool = False,
) -> None:
    """Write one MCP call to the mcp_events table. Never raises: a broken audit write must not stop the call.

    Arguments are stored masked; the result text is never stored (only its size).
    """
    try:
        scope = audit_scope.get()
        kind = "list" if listing else "write" if tool in settings.mcp_confirmed_tool_names else "read"
        row = McpEvent(
            request_id=request_id.get(),
            employee_id=scope.employee_id if scope else None,
            kind=kind,
            tool=tool,
            status="failure" if error else "success",
            action_id=action_id,
            arguments=await _safe_arguments(arguments),
            result_chars=len(result) if result is not None else None,
            result_items=items if items is not None else _count_items(result),
            error=mask_sensitive(f"{type(error).__name__}: {error}")[:300] if error else None,
            started_at=started_at,
            duration_ms=duration_ms,
        )
        async with SessionLocal() as db:
            db.add(row)
            await db.commit()
    except Exception:
        logger.exception("Could not write the MCP audit record for '%s'", tool)


async def _safe_arguments(arguments: dict[str, Any] | None) -> dict[str, Any] | None:
    """Cut long text, then mask: tokens/phones/emails by pattern (emails keep first letter + domain, so an
    outside domain is still visible), then names and the rest of the PII with the request's vault."""
    if arguments is None:
        return None
    value = _walk(_cut(arguments), mask_sensitive)
    scope = audit_scope.get()
    return await scope.vault.mask_value(value) if scope else value


def _cut(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= MAX_TEXT_CHARS else f"{value[:MAX_TEXT_CHARS]}…[{len(value)} chars in total]"
    if isinstance(value, dict):
        return {k: _cut(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_cut(v) for v in value]
    return value


def _walk(value: Any, fn) -> Any:
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, dict):
        return {k: _walk(v, fn) for k, v in value.items()}
    if isinstance(value, list):
        return [_walk(v, fn) for v in value]
    return value


def _count_items(result: str | None) -> int | None:
    try:
        data = json.loads(result) if result else None
    except ValueError:
        return None
    return len(data) if isinstance(data, list) else None


async def purge_loop() -> None:
    """Delete records older than MCP_AUDIT_RETENTION_DAYS: once at startup, then every day."""
    while True:
        try:
            cutoff = datetime.now(UTC) - timedelta(days=settings.mcp_audit_retention_days)
            async with SessionLocal() as db:
                result = await db.execute(delete(McpEvent).where(McpEvent.created_at < cutoff))
                await db.commit()
            if result.rowcount:
                logger.info("Purged %d MCP audit records older than %s", result.rowcount, cutoff.date())
        except Exception:
            logger.exception("Could not purge old MCP audit records")
        await asyncio.sleep(PURGE_EVERY_SECONDS)
