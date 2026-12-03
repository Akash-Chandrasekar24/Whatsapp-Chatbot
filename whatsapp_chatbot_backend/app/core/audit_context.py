from contextvars import ContextVar
from dataclasses import dataclass

from app.core.pii import PiiVault


@dataclass
class AuditScope:
    """Who a request is for, and the vault that masks its text. Lets the MCP client audit a call on its own."""

    employee_id: int
    vault: PiiVault


# Set by the channel (WhatsApp message id) and by the agent (employee + vault) for each message.
request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
audit_scope: ContextVar[AuditScope | None] = ContextVar("audit_scope", default=None)
