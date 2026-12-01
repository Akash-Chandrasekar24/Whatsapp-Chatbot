class DomoError(Exception):
    """Domo API call failed (after retries)."""


class MicrosoftAuthError(Exception):
    """Microsoft sign-in or token request failed. The message is safe to show the employee."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code  # Microsoft error code, e.g. "invalid_grant"


class McpError(Exception):
    """MCP server call failed."""
