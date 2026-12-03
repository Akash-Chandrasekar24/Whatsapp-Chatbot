import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp_types import TextContent

from app.core.exceptions import McpError, McpToolError
from app.schemas.agent import ToolSpec
from app.services import mcp_audit_service

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _open(url: str, access_token: str) -> AsyncIterator[Client]:
    """Connect to an MCP server as one employee (their token goes in the Authorization header)."""
    http = create_mcp_http_client(headers={"Authorization": f"Bearer {access_token}"})
    async with http, Client(streamable_http_client(url, http_client=http)) as client:
        yield client


async def list_tools(url: str, access_token: str) -> list[ToolSpec]:
    """All tools the MCP server offers to this employee. Audited like every MCP call."""
    started_at, timer = datetime.now(UTC), time.perf_counter()
    tools, error = None, None
    try:
        tools = await _list_tools(url, access_token)
        return tools
    except BaseException as exc:
        error = exc
        raise
    finally:
        await mcp_audit_service.record(
            tool="list_tools",
            started_at=started_at,
            duration_ms=int((time.perf_counter() - timer) * 1000),
            items=len(tools) if tools is not None else None,
            error=error,
            listing=True,
        )


async def call_tool(
    url: str, access_token: str, name: str, arguments: dict[str, Any], *, action_id: int | None = None
) -> str:
    """Run one MCP tool and return its text output. Every call is written to the mcp_events audit table
    (arguments masked, result size only). `action_id` is the confirmed draft, for writes."""
    started_at, timer = datetime.now(UTC), time.perf_counter()
    result, error = None, None
    try:
        result = await _call_tool(url, access_token, name, arguments)
        return result
    except BaseException as exc:
        error = exc
        raise
    finally:
        await mcp_audit_service.record(
            tool=name,
            started_at=started_at,
            duration_ms=int((time.perf_counter() - timer) * 1000),
            arguments=arguments,
            result=result,
            error=error,
            action_id=action_id,
        )


async def _list_tools(url: str, access_token: str) -> list[ToolSpec]:
    try:
        async with _open(url, access_token) as client:
            tools = []
            cursor = None
            while True:
                page = await client.list_tools(cursor=cursor)
                tools += [
                    ToolSpec(
                        name=t.name,
                        description=t.description or "",
                        input_schema=t.input_schema,
                        source="mcp",
                    )
                    for t in page.tools
                ]
                cursor = page.next_cursor
                if not cursor:
                    return tools
    except Exception as exc:
        logger.warning("MCP list_tools failed: %s", type(exc).__name__, exc_info=True)
        raise McpError(f"Could not list MCP tools ({type(exc).__name__})") from exc


async def _call_tool(url: str, access_token: str, name: str, arguments: dict[str, Any]) -> str:
    try:
        async with _open(url, access_token) as client:
            result = await client.call_tool(name, arguments)
    except Exception as exc:  # the call itself failed, e.g. connection error or timeout
        logger.warning("MCP call_tool '%s' failed: %s", name, type(exc).__name__, exc_info=True)
        raise McpError(f"MCP tool call failed ({type(exc).__name__})") from exc

    text = "\n".join(block.text for block in result.content if isinstance(block, TextContent))
    if result.is_error:
        raise McpToolError(text[:300] or "the tool returned an error")
    return text
