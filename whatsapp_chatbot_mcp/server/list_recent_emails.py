from typing import Any

from server.graph import MESSAGE_FIELDS, clamp_limit, format_message, graph_get


async def list_recent_emails(limit: int = 10) -> list[dict[str, Any]]:
    """List the employee's newest inbox emails, read or unread (sender, subject, date, short preview)."""
    data = await graph_get(
        "/me/mailFolders/inbox/messages",
        {"$orderby": "receivedDateTime desc", "$top": clamp_limit(limit), "$select": MESSAGE_FIELDS},
    )
    return [format_message(message) for message in data.get("value", [])]
