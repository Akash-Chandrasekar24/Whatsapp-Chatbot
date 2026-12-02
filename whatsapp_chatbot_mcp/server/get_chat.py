from typing import Any
from urllib.parse import quote

from fastmcp.exceptions import ToolError

from server.graph import graph_get
from server.list_chats import format_chat


async def get_chat(chat_id: str) -> dict[str, Any]:
    """Look up one Teams chat by id (id, name, members). Used to show who a message would go to."""
    chat_id = chat_id.strip()
    if not chat_id:
        raise ToolError("chat_id must not be empty.")
    chat = await graph_get(f"/me/chats/{quote(chat_id, safe='')}", {"$expand": "members"})
    return format_chat(chat)
