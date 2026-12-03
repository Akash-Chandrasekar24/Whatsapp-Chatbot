from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class McpEvent(Base):
    """One row per MCP call (list tools, read, write). Kept MCP_AUDIT_RETENTION_DAYS, then deleted.

    `arguments` is stored masked (PII placeholders, emails reduced to first letter + domain, long text cut):
    the audit trail must not become another place where Outlook content leaks. Result text is never stored,
    only its size.
    """

    __tablename__ = "mcp_events"
    __table_args__ = (
        CheckConstraint("kind IN ('list', 'read', 'write')", name="kind_valid"),
        CheckConstraint("status IN ('success', 'failure')", name="status_valid"),
        Index(None, "employee_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    request_id: Mapped[str | None] = mapped_column(String(100), index=True)  # the WhatsApp message id
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.employee_id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(10))
    tool: Mapped[str] = mapped_column(String(100), index=True)
    status: Mapped[str] = mapped_column(String(20))
    action_id: Mapped[int | None] = mapped_column(BigInteger)  # the confirmed draft, for writes
    arguments: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    result_chars: Mapped[int | None] = mapped_column(Integer)
    result_items: Mapped[int | None] = mapped_column(Integer)  # list length, when the result is a list
    error: Mapped[str | None] = mapped_column(String(300))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
