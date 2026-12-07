"""Only our backend may call this server, and only for the call the employee approved.

The backend signs every connection (HMAC with a shared secret). The signature covers the tool name, a hash of
the arguments, a hash of the employee's Microsoft token, an expiry and, for writes, the confirmed draft id.
Modes: off | log (report problems, let the call through; use while rolling out) | enforce (reject).
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any

from fastmcp.exceptions import AuthorizationError
from fastmcp.server.dependencies import get_http_headers
from fastmcp.server.middleware import Middleware, MiddlewareContext

logger = logging.getLogger("mcp.caller_auth")
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def args_hash(arguments: dict[str, Any] | None) -> str:
    return hashlib.sha256(
        json.dumps(arguments or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


class CallerAuth(Middleware):
    def __init__(self, secret: str, mode: str, write_tools: set[str]) -> None:
        self._secret = secret.encode()
        self.mode = mode
        self._writes = write_tools
        self._used: dict[str, float] = {}  # write-call ids already run (a signed write works only once)

    @classmethod
    def from_env(cls, write_tools: set[str], host: str) -> "CallerAuth":
        secret, mode = os.getenv("MCP_SHARED_SECRET", ""), os.getenv("MCP_AUTH_MODE", "log")
        if mode not in {"off", "log", "enforce"}:
            raise SystemExit(f"MCP_AUTH_MODE must be off, log or enforce (got {mode!r})")
        if mode != "off" and not secret:
            logger.warning("MCP_SHARED_SECRET is not set: every call will fail the caller check (mode=%s)", mode)
        if host not in LOCAL_HOSTS and not (mode == "enforce" and secret):
            raise SystemExit(f"Refusing to listen on {host}: set MCP_AUTH_MODE=enforce and MCP_SHARED_SECRET first")
        return cls(secret, mode, write_tools)

    async def on_message(self, context: MiddlewareContext[Any], call_next: Any) -> Any:
        if self.mode != "off":
            if reason := self._reason(context):
                logger.warning("Caller check failed: %s (method=%s, mode=%s)", reason, context.method, self.mode)
                if self.mode == "enforce":
                    raise AuthorizationError(f"Caller not allowed: {reason}")
        return await call_next(context)

    def _reason(self, context: MiddlewareContext[Any]) -> str | None:
        """Why this message must be refused, or None if it is fine."""
        headers = get_http_headers(include={"authorization"})
        body, signature = headers.get("x-mcp-claims"), headers.get("x-mcp-signature", "")
        if not body or not signature:
            return "not signed"
        expected = hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return "bad signature"
        try:
            claims = json.loads(base64.urlsafe_b64decode(body))
            now = time.time()
            if claims["exp"] < now:
                return "expired"
            token = headers.get("authorization", "").partition(" ")[2]
            if claims["tok"] != hashlib.sha256(token.encode()).hexdigest()[:16]:
                return "signed for a different Microsoft token"
            if context.method != "tools/call":
                # Listing tools is harmless metadata, and the client lists them before every tool call, over a
                # connection signed for that call. So any valid signature from our backend is enough here.
                return None
            name, arguments = context.message.name, context.message.arguments
            if claims["tool"] != name:
                return f"signed for {claims['tool']}, not {name}"
            if claims["args"] != args_hash(arguments):
                return "arguments differ from what the backend signed"
            if name in self._writes:
                if not isinstance(claims.get("act"), int):
                    return "write without a confirmed draft"
                self._used = {j: e for j, e in self._used.items() if e > now}
                if claims["jti"] in self._used:
                    return "signed write already used"
                self._used[claims["jti"]] = claims["exp"]
        except (ValueError, KeyError, TypeError):
            return "malformed claims"
        return None
