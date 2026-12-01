import logging
import time

from app.agent.skills import inactive_skills
from app.core.config import settings
from app.integrations import mcp_client
from app.schemas.agent import ToolSpec

logger = logging.getLogger(__name__)

# employee_id -> (expires at, tools the MCP server offers). Memory only, resets on restart.
_cache: dict[int, tuple[float, list[ToolSpec]]] = {}


async def get_allowed_mcp_tools(employee_id: int, access_token: str) -> list[ToolSpec]:
    """MCP tools the agent may use: what the server offers, filtered by MCP_ALLOWED_TOOLS."""
    url = settings.microsoft_mcp_url
    if not url:
        return []

    cached = _cache.get(employee_id)
    if cached and time.monotonic() < cached[0]:
        offered = cached[1]
    else:
        offered = await mcp_client.list_tools(url, access_token)
        _cache[employee_id] = (time.monotonic() + settings.tool_cache_seconds, offered)
        logger.info(
            "MCP server offers tools: %s | allowed in MCP_ALLOWED_TOOLS: %s",
            [t.name for t in offered],
            sorted(settings.mcp_allowed_tool_names) or "none",
        )

    allowed = [tool for tool in offered if tool.name in settings.mcp_allowed_tool_names]
    inactive = inactive_skills({t.name for t in allowed} | {"connect_microsoft_account"})
    if inactive:
        logger.info("Skills hidden (missing tools): %s", inactive)
    return allowed
