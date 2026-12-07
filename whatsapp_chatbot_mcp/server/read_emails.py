import asyncio
from typing import Any

from fastmcp.exceptions import ToolError

from server.read_email import read_email

MAX_EMAILS = 5
BODY_CHARS = 1500  # per mail, so a batch stays small enough for the model


async def read_emails(message_ids: list[str]) -> list[dict[str, Any]]:
    """Read several emails in full at once (up to 5, each cut to a short body). Use this instead of calling
    read_email in turn when the employee wants the details of more than one mail. Get the ids from a list or search."""
    ids = [i.strip() for i in message_ids if i and i.strip()]
    if not ids:
        raise ToolError("message_ids must not be empty.")
    if len(ids) > MAX_EMAILS:
        raise ToolError(f"Read at most {MAX_EMAILS} emails at once.")
    results = await asyncio.gather(*(read_email(i) for i in ids), return_exceptions=True)
    out = []
    for message_id, result in zip(ids, results):
        if isinstance(result, Exception):  # one bad id must not lose the others
            out.append({"id": message_id, "error": "Could not read this email."})
            continue
        body = result["body"]
        out.append({**result, "body": body[:BODY_CHARS], "body_cut": result["body_cut"] or len(body) > BODY_CHARS})
    return out
