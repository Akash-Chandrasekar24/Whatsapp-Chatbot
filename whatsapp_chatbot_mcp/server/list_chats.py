from typing import Any

from server.graph import clamp_limit, graph_get

MAX_MEMBERS = 6
FETCH = 50  # chats fetched, then sorted newest first (Graph does not sort this list for us)


def format_chat(chat: dict[str, Any]) -> dict[str, Any]:
    """id, a readable name (the topic, or the member names) and who is in it."""
    members = [m.get("displayName") for m in chat.get("members") or [] if m.get("displayName")]
    return {
        "id": chat.get("id"),
        "name": chat.get("topic") or ", ".join(members[:MAX_MEMBERS]) or "(chat)",
        "type": chat.get("chatType"),
        "members": members[:MAX_MEMBERS],
    }


async def list_chats(limit: int = 10) -> list[dict[str, Any]]:
    """List the employee's most recent Teams chats (id, name, members). Use the id to read or send messages."""
    data = await graph_get("/me/chats", {"$expand": "members", "$top": FETCH})
    chats = sorted(data.get("value", []), key=lambda c: c.get("lastUpdatedDateTime") or "", reverse=True)
    return [format_chat(c) for c in chats[: clamp_limit(limit)]]
