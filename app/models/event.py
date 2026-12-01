from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Event(Base):
    """Audit log of agent activity: tool calls, sign-ins, errors, timings.

    employee_id uses ON DELETE SET NULL (not CASCADE): audit records must
    survive even if the employee is removed.
    """

    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("status IN ('success', 'failure')", name="status_valid"),
        Index(None, "employee_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    employee_id: Mapped[int | None] = mapped_column(
        ForeignKey("employees.employee_id", ondelete="SET NULL")
    )
    event_type: Mapped[str] = mapped_column(String(100), index=True)
    status: Mapped[str] = mapped_column(String(20))
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
