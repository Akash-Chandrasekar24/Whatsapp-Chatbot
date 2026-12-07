import os
from typing import Any
from urllib.parse import quote

import httpx
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_headers

from server.localtime import format_local

GRAPH_BASE_URL = os.getenv("GRAPH_BASE_URL", "https://graph.microsoft.com/v1.0")
MESSAGE_FIELDS = "id,subject,from,receivedDateTime,isRead,bodyPreview"
MAX_LIMIT = 25
PREVIEW_CHARS = 200


def get_access_token() -> str:
    """The employee's Microsoft token, sent by the backend in the Authorization header."""
    header = get_http_headers(include={"authorization"}).get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise ToolError("Missing access token.")
    return token


def clamp_limit(limit: int) -> int:
    return max(1, min(limit, MAX_LIMIT))


async def graph_get(
    path: str, params: dict[str, Any], extra_headers: dict[str, str] | None = None
) -> dict[str, Any]:
    """GET a Microsoft Graph path as the signed-in employee. Raises ToolError with a short reason."""
    # Spaces must be %20 (not +) for Graph's $filter and $search.
    query = "&".join(f"{key}={quote(str(value), safe='')}" for key, value in params.items())
    return await _send("GET", f"{path}?{query}", None, extra_headers)


async def graph_post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    """POST JSON to a Microsoft Graph path as the signed-in employee."""
    return await _send("POST", path, body, None)


async def graph_patch(path: str, body: dict[str, Any]) -> dict[str, Any]:
    """PATCH JSON to a Microsoft Graph path as the signed-in employee."""
    return await _send("PATCH", path, body, None)


async def graph_delete(path: str) -> dict[str, Any]:
    """DELETE a Microsoft Graph path as the signed-in employee."""
    return await _send("DELETE", path, None, None)


async def _send(
    method: str, path_and_query: str, body: dict[str, Any] | None, extra_headers: dict[str, str] | None
) -> dict[str, Any]:
    token = get_access_token()
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.request(
                method,
                f"{GRAPH_BASE_URL}{path_and_query}",
                json=body,
                headers={"Authorization": f"Bearer {token}", **(extra_headers or {})},
            )
    except httpx.HTTPError as exc:
        raise ToolError(f"Could not reach Microsoft Graph ({type(exc).__name__}).") from exc

    if response.status_code in (200, 201, 202, 204):
        return response.json() if response.content else {}  # sendMail answers 202 with no body
    if response.status_code == 401 and "InvalidAuthenticationToken" in response.text:
        raise ToolError("Microsoft rejected the access token (expired or not valid for Microsoft Graph).")
    if response.status_code == 401:
        # Outlook answers an empty 401 when the token is fine but the account has no mailbox.
        raise ToolError("Outlook did not allow access. This account probably has no Outlook mailbox.")
    if response.status_code == 403:
        raise ToolError(
            "This account has not allowed that access (a permission is missing). Reconnect Microsoft to approve it."
        )
    if response.status_code == 404 and "MailboxNotEnabled" in response.text:
        raise ToolError("This Microsoft account has no Outlook mailbox.")
    if response.status_code == 404:
        raise ToolError("That item was not found (the id may be wrong, or it was deleted).")
    raise ToolError(f"Microsoft Graph returned HTTP {response.status_code}.")


def format_address(entry: dict[str, Any] | None) -> str:
    """'Name <address>' from a Graph recipient such as {"emailAddress": {"name": ..., "address": ...}}."""
    email = (entry or {}).get("emailAddress") or {}
    address = email.get("address")
    return f"{email.get('name', '')} <{address}>".strip() if address else "(unknown)"


def format_message(message: dict[str, Any]) -> dict[str, Any]:
    """Keep only what the assistant needs from one Graph message."""
    return {
        "id": message.get("id"),
        "from": format_address(message.get("from")),
        "subject": message.get("subject") or "(no subject)",
        "received": format_local(message.get("receivedDateTime")),
        "unread": not message.get("isRead", True),
        "preview": (message.get("bodyPreview") or "")[:PREVIEW_CHARS],
    }
