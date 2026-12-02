from typing import Any

from fastmcp.exceptions import ToolError

from server.graph import MESSAGE_FIELDS, clamp_limit, format_message, graph_get

MAX_QUERY_CHARS = 200


async def search_emails(query: str, limit: int = 10) -> list[dict[str, Any]]:
    """Search the employee's emails by text, sender or subject (sender, subject, date, short preview)."""
    query = query.replace('"', " ").strip()[:MAX_QUERY_CHARS]
    if not query:
        raise ToolError("query must not be empty.")
    data = await graph_get(
        "/me/messages",
        {"$search": f'"{query}"', "$top": clamp_limit(limit), "$select": MESSAGE_FIELDS},
    )
    return [format_message(message) for message in data.get("value", [])]
