import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp_types import TextContent

from app.core import mcp_signing
from app.core.config import settings
from app.core.exceptions import McpError, McpToolError
from app.schemas.agent import ToolSpec
from app.services import mcp_audit_service

logger = logging.getLogger(__name__)


def _gateway(url: str) -> bool:
    """Only the Microsoft MCP server goes through the LiteLLM gateway, and only when it is configured."""
    return bool(settings.mcp_gateway_url) and url == settings.microsoft_mcp_url


def _prefix() -> str:
    return f"{settings.mcp_gateway_server}-"  # the gateway lists every tool as "<server>-<tool>"


def _unreachable(exc: BaseException) -> bool:
    """True if the request never reached the server (so a write cannot have run). Connection errors can arrive
    wrapped in an exception group or as the cause of another error."""
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        return True
    inner = getattr(exc, "exceptions", None) or ([exc.__cause__] if exc.__cause__ else [])
    return any(_unreachable(e) for e in inner)


@asynccontextmanager
async def _open(url: str, access_token: str, signed: dict[str, str], gateway: bool = False) -> AsyncIterator[Client]:
    """Connect to an MCP server as one employee (their token goes in the Authorization header).
    `signed` proves the call comes from this backend (see mcp_signing). With `gateway`, the connection goes to the
    LiteLLM gateway instead: the gateway has its own key (x-litellm-api-key), because Authorization must stay the
    employee's token for the MCP server behind it."""
    headers = {"Authorization": f"Bearer {access_token}", **signed}
    if gateway:
        url = settings.mcp_gateway_url
        if settings.litellm_api_key:
            headers["x-litellm-api-key"] = f"Bearer {settings.litellm_api_key.get_secret_value()}"
    http = create_mcp_http_client(headers=headers)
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
        result = await _call_tool(url, access_token, name, arguments, action_id)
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
    if _gateway(url):
        try:
            return await _list_tools_from(url, access_token, gateway=True)
        except McpError:
            logger.warning("MCP gateway did not list tools; asking the MCP server directly")
    return await _list_tools_from(url, access_token, gateway=False)


async def _list_tools_from(url: str, access_token: str, gateway: bool) -> list[ToolSpec]:
    try:
        signed = mcp_signing.headers(tool="list_tools", access_token=access_token)
        async with _open(url, access_token, signed, gateway) as client:
            tools = []
            cursor = None
            while True:
                page = await client.list_tools(cursor=cursor)
                tools += [
                    ToolSpec(
                        name=t.name.removeprefix(_prefix()) if gateway else t.name,
                        description=t.description or "",
                        input_schema=t.input_schema,
                        source="mcp",
                    )
                    for t in page.tools
                    if not gateway or t.name.startswith(_prefix())  # the gateway may list other servers' tools too
                ]
                cursor = page.next_cursor
                if not cursor:
                    return tools
    except Exception as exc:
        logger.warning("MCP list_tools failed: %s", type(exc).__name__, exc_info=True)
        raise McpError(f"Could not list MCP tools ({type(exc).__name__})") from exc


async def _call_tool(
    url: str, access_token: str, name: str, arguments: dict[str, Any], action_id: int | None
) -> str:
    # The signature is for the real tool name: the gateway removes its prefix before the MCP server sees the call.
    signed = mcp_signing.headers(tool=name, access_token=access_token, arguments=arguments, action_id=action_id)
    use_gateway = _gateway(url)
    try:
        try:
            async with _open(url, access_token, signed, use_gateway) as client:
                result = await client.call_tool(_prefix() + name if use_gateway else name, arguments)
        except Exception as exc:
            if not (use_gateway and _unreachable(exc)):
                raise
            # The gateway is down: the call never left, so it is safe to send it straight to the MCP server.
            logger.warning("MCP gateway unreachable; calling '%s' on the MCP server directly", name)
            async with _open(url, access_token, signed) as client:
                result = await client.call_tool(name, arguments)
    except Exception as exc:  # the call itself failed, e.g. connection error or timeout
        logger.warning("MCP call_tool '%s' failed: %s", name, type(exc).__name__, exc_info=True)
        raise McpError(f"MCP tool call failed ({type(exc).__name__})") from exc

    text = "\n".join(block.text for block in result.content if isinstance(block, TextContent))
    if result.is_error:
        raise McpToolError(text[:300] or "the tool returned an error")
    return text
