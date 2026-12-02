import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp_types import TextContent

from app.core.exceptions import McpError, McpToolError
from app.schemas.agent import ToolSpec

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _open(url: str, access_token: str) -> AsyncIterator[Client]:
    """Connect to an MCP server as one employee (their token goes in the Authorization header)."""
    http = create_mcp_http_client(headers={"Authorization": f"Bearer {access_token}"})
    async with http, Client(streamable_http_client(url, http_client=http)) as client:
        yield client


async def list_tools(url: str, access_token: str) -> list[ToolSpec]:
    """All tools the MCP server offers to this employee."""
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


async def call_tool(url: str, access_token: str, name: str, arguments: dict[str, Any]) -> str:
    """Run one MCP tool and return its text output."""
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
