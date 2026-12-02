import logging
import time

from app.agent.skills import inactive_skills
from app.core.config import settings
from app.integrations import mcp_client
from app.schemas.agent import ToolSpec
from app.services.action_types import ACTIONS

logger = logging.getLogger(__name__)

# employee_id -> (expires at, tools the MCP server offers). Memory only, resets on restart.
_cache: dict[int, tuple[float, list[ToolSpec]]] = {}


async def get_mcp_tools(employee_id: int, access_token: str) -> tuple[list[ToolSpec], set[str]]:
    """Returns (read tools the model may call, write tools this server offers that are turned on).

    The model may only call tools named in MCP_ALLOWED_TOOLS. Write tools (MCP_CONFIRMED_TOOLS) are never given
    to the model: our code runs them only after the employee confirms a saved draft.
    """
    url = settings.microsoft_mcp_url
    if not url:
        return [], set()

    cached = _cache.get(employee_id)
    if cached and time.monotonic() < cached[0]:
        offered = cached[1]
        fresh = False
    else:
        offered = await mcp_client.list_tools(url, access_token)
        _cache[employee_id] = (time.monotonic() + settings.tool_cache_seconds, offered)
        fresh = True

    offered_names = {t.name for t in offered}
    allowed = [tool for tool in offered if tool.name in settings.mcp_allowed_tool_names]
    writable = offered_names & settings.mcp_confirmed_tool_names

    if fresh:
        available = {t.name for t in allowed} | {a.propose_tool for a in ACTIONS.values() if a.mcp_tool in writable}
        logger.info(
            "MCP server offers: %s | read tools on: %s | write tools on: %s",
            sorted(offered_names),
            sorted(t.name for t in allowed) or "none",
            sorted(writable) or "none",
        )
        hidden = inactive_skills(available | {"connect_microsoft_account"})
        if hidden:
            logger.info("Skills hidden (missing tools): %s", hidden)
    return allowed, writable
