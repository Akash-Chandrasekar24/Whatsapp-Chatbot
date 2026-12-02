from typing import Any
from urllib.parse import quote

from fastmcp.exceptions import ToolError

from server.graph import clamp_limit, graph_get
from server.localtime import format_local
from server.text import html_to_text

TEXT_CHARS = 1000


async def read_chat_messages(chat_id: str, limit: int = 15) -> list[dict[str, Any]]:
    """Read the latest messages of one Teams chat, oldest first (sender, time, text). Get chat_id from list_chats."""
    chat_id = chat_id.strip()
    if not chat_id:
        raise ToolError("chat_id must not be empty.")
    data = await graph_get(
        f"/me/chats/{quote(chat_id, safe='')}/messages",
        {"$top": clamp_limit(limit), "$orderby": "createdDateTime desc"},
    )
    messages = []
    for item in reversed(data.get("value", [])):
        if item.get("messageType") != "message" or item.get("deletedDateTime"):
            continue  # skip system events and deleted messages
        sender = ((item.get("from") or {}).get("user") or {}).get("displayName") or "(unknown)"
        text = html_to_text((item.get("body") or {}).get("content") or "")
        messages.append(
            {"from": sender, "sent": format_local(item.get("createdDateTime")), "text": text[:TEXT_CHARS]}
        )
    return messages
