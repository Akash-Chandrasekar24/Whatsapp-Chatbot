from typing import Any

from server.graph import MESSAGE_FIELDS, clamp_limit, format_message, graph_get


async def list_unread_emails(limit: int = 10) -> list[dict[str, Any]]:
    """List the employee's newest unread inbox emails (sender, subject, date, short preview)."""
    data = await graph_get(
        "/me/mailFolders/inbox/messages",
        {
            # Graph only allows sorting by a property that is also in the filter.
            "$filter": "isRead eq false and receivedDateTime ge 1900-01-01T00:00:00Z",
            "$orderby": "receivedDateTime desc",
            "$top": clamp_limit(limit),
            "$select": MESSAGE_FIELDS,
        },
    )
    return [format_message(message) for message in data.get("value", [])]
