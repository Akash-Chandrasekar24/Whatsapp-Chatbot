from typing import Any

from server.graph import clamp_limit, graph_get
from server.list_chats import FETCH, format_chat
from server.text import html_to_text

PREVIEW_CHARS = 80


async def list_unread_chats(limit: int = 10) -> list[dict[str, Any]]:
    """Teams chats whose newest message the employee has not read yet (and did not write): chat name, who wrote it,
    a short preview and when. Needs the Chat.Read permission (work or school accounts only)."""
    me = (await graph_get("/me", {"$select": "id"})).get("id")
    data = await graph_get("/me/chats", {"$expand": "members,lastMessagePreview", "$top": FETCH})
    unread = []
    for chat in data.get("value", []):
        last = chat.get("lastMessagePreview") or {}
        read_up_to = (chat.get("viewpoint") or {}).get("lastMessageReadDateTime") or ""
        sender = ((last.get("from") or {}).get("user")) or {}
        if not last or last.get("isDeleted") or last.get("messageType") != "message":
            continue  # nothing there, or a system event (someone joined...), not a message
        if sender.get("id") == me or (last.get("createdDateTime") or "") <= read_up_to:
            continue  # the employee wrote it, or has already read it
        body = html_to_text((last.get("body") or {}).get("content") or "")
        unread.append(
            {
                "chat": format_chat(chat)["name"],
                "from": sender.get("displayName") or "someone",
                "preview": body[:PREVIEW_CHARS] + ("..." if len(body) > PREVIEW_CHARS else ""),
                "when": last.get("createdDateTime"),
            }
        )
    unread.sort(key=lambda c: c["when"] or "", reverse=True)
    return unread[: clamp_limit(limit)]
