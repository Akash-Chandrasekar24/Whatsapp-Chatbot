from typing import Any

from fastmcp.exceptions import ToolError

from server.get_event import event_path, fetch_event
from server.graph import graph_delete, graph_post
from server.validation import require_text

MAX_COMMENT = 500


async def cancel_event(event_id: str, comment: str | None = None) -> dict[str, Any]:
    """Cancel a calendar event the employee organizes. With attendees, Outlook sends them a cancellation (with the
    optional comment); with none, the event is deleted from the calendar."""
    path = event_path(event_id)
    comment = require_text(comment, "comment", MAX_COMMENT) if comment and comment.strip() else ""

    event = await fetch_event(event_id)
    if not event.get("isOrganizer"):
        raise ToolError("You are not the organizer of this meeting, so you cannot cancel it for everyone.")
    notified = len(event.get("attendees") or [])
    if notified:
        await graph_post(f"{path}/cancel", {"comment": comment})
    else:
        await graph_delete(path)
    return {"id": event_id, "cancelled": True, "attendees_notified": notified}
