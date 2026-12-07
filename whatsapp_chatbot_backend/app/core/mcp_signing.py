"""Signs each MCP connection so the MCP server knows it comes from this backend, for this exact call.

The server (whatsapp_chatbot_mcp/server/caller_auth.py) checks the signature. Keep the two in step.
"""

import base64
import hashlib
import hmac
import json
import time
import uuid
from typing import Any

from app.core import audit_context
from app.core.config import settings

VALID_SECONDS = 30  # the signature is for one call, which opens, runs and closes within a second or two


def args_hash(arguments: dict[str, Any] | None) -> str:
    return hashlib.sha256(
        json.dumps(arguments or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def headers(
    *, tool: str, access_token: str, arguments: dict[str, Any] | None = None, action_id: int | None = None
) -> dict[str, str]:
    """HTTP headers for one MCP call. `action_id` is the confirmed draft (writes only). No secret = no headers."""
    secret = settings.mcp_shared_secret
    if secret is None:
        return {}
    scope = audit_context.audit_scope.get()
    claims = {
        "emp": scope.employee_id if scope else None,
        "tool": tool,
        "args": args_hash(arguments),
        "tok": hashlib.sha256(access_token.encode()).hexdigest()[:16],
        "exp": int(time.time()) + VALID_SECONDS,
        "act": action_id,
        "jti": uuid.uuid4().hex,
    }
    body = base64.urlsafe_b64encode(json.dumps(claims, sort_keys=True, separators=(",", ":")).encode()).decode()
    signature = hmac.new(secret.get_secret_value().encode(), body.encode(), hashlib.sha256).hexdigest()
    return {"X-MCP-Claims": body, "X-MCP-Signature": signature}
