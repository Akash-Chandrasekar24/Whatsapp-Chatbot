from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class WebhookEvent(Base):
    """One WhatsApp message received. The unique message_id stops a retried delivery being handled twice.

    The message text is not stored here (the agent's chat is in message_history).
    employee_id uses ON DELETE SET NULL, like the audit log.
    """

    __tablename__ = "webhook_events"
    __table_args__ = (CheckConstraint("status IN ('received', 'done', 'failed')", name="status_valid"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    message_id: Mapped[str] = mapped_column(String(255), unique=True)
    sender_phone: Mapped[str] = mapped_column(String(20), index=True)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.employee_id", ondelete="SET NULL"))
    message_type: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="received")
    note: Mapped[str | None] = mapped_column(String(100))  # why: unknown_phone, rate_limited, send_failed ...
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # time WhatsApp says it was sent
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())  # we got it
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # reply sent or failed
