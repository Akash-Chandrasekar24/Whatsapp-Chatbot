class DomoError(Exception):
    """Domo API call failed (after retries)."""


class MicrosoftAuthError(Exception):
    """Microsoft sign-in or token request failed. The message is safe to show the employee."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code  # Microsoft error code, e.g. "invalid_grant"


class McpError(Exception):
    """MCP server call failed (no answer, or an error answer)."""


class McpToolError(McpError):
    """The MCP tool ran and answered with an error. The message is its own, short reason."""


class WhatsAppError(Exception):
    """Sending a WhatsApp message failed (after retries)."""


class TavilyError(Exception):
    """Tavily web search failed or was blocked."""
