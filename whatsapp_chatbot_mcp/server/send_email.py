from typing import Any

from fastmcp.exceptions import ToolError

from server.graph import graph_post
from server.validation import clean_emails, require_text

MAX_RECIPIENTS = 20
MAX_SUBJECT = 200
MAX_BODY = 5000


async def send_email(to: list[str], subject: str, body: str, cc: list[str] | None = None) -> dict[str, Any]:
    """Send a plain-text email from the employee's own mailbox."""
    recipients = clean_emails(to, "to", MAX_RECIPIENTS)
    if not recipients:
        raise ToolError("to must have at least one email address.")
    copies = clean_emails(cc, "cc", MAX_RECIPIENTS)
    message = {
        "subject": require_text(subject, "subject", MAX_SUBJECT),
        "body": {"contentType": "Text", "content": require_text(body, "body", MAX_BODY)},
        "toRecipients": [{"emailAddress": {"address": a}} for a in recipients],
        "ccRecipients": [{"emailAddress": {"address": a}} for a in copies],
    }
    await graph_post("/me/sendMail", {"message": message, "saveToSentItems": True})
    return {"sent": True, "to_count": len(recipients), "cc_count": len(copies)}
