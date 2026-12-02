from typing import Any
from urllib.parse import quote

from fastmcp.exceptions import ToolError

from server.graph import graph_post
from server.validation import require_text

MAX_MESSAGE = 4000


async def send_chat_message(chat_id: str, message: str) -> dict[str, Any]:
    """Send a plain-text message to one Teams chat as the employee."""
    chat_id = chat_id.strip()
    if not chat_id:
        raise ToolError("chat_id must not be empty.")
    text = require_text(message, "message", MAX_MESSAGE)
    sent = await graph_post(f"/me/chats/{quote(chat_id, safe='')}/messages", {"body": {"content": text}})
    return {"sent": True, "id": sent.get("id")}
