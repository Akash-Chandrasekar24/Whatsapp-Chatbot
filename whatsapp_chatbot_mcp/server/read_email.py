from typing import Any
from urllib.parse import quote

from fastmcp.exceptions import ToolError

from server.graph import format_address, graph_get
from server.localtime import format_local

BODY_CHARS = 4000
FIELDS = "id,subject,from,toRecipients,ccRecipients,receivedDateTime,body,hasAttachments"


async def read_email(message_id: str) -> dict[str, Any]:
    """Read one email in full (sender, recipients, subject, date, text body). Get message_id from a list or search."""
    message_id = message_id.strip()
    if not message_id:
        raise ToolError("message_id must not be empty.")
    message = await graph_get(
        f"/me/messages/{quote(message_id, safe='')}",
        {"$select": FIELDS},
        extra_headers={"Prefer": 'outlook.body-content-type="text"'},
    )
    body = ((message.get("body") or {}).get("content") or "").strip()
    return {
        "id": message.get("id"),
        "from": format_address(message.get("from")),
        "to": [format_address(r) for r in message.get("toRecipients") or []],
        "cc": [format_address(r) for r in message.get("ccRecipients") or []],
        "subject": message.get("subject") or "(no subject)",
        "received": format_local(message.get("receivedDateTime")),
        "has_attachments": bool(message.get("hasAttachments")),
        "body": body[:BODY_CHARS],
        "body_cut": len(body) > BODY_CHARS,
    }
