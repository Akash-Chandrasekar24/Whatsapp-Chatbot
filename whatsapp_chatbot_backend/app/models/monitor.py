from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class HealthCheck(Base):
    """One probe of one component (written by the monitor every MONITOR_INTERVAL_SECONDS).

    The component "app" is the heartbeat of this process itself: a gap in its rows is a period when the app was down.
    """

    __tablename__ = "health_checks"
    __table_args__ = (Index(None, "component", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    component: Mapped[str] = mapped_column(String(50))
    ok: Mapped[bool] = mapped_column(Boolean)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class HttpStat(Base):
    """HTTP requests per minute and route: how many, how many failed, and how long they took."""

    __tablename__ = "http_stats"

    minute: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    route: Mapped[str] = mapped_column(String(100), primary_key=True)  # "POST /webhook/whatsapp"
    count: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)  # 5xx
    rejected: Mapped[int] = mapped_column(Integer, default=0)  # 4xx (bad signature, unknown route data, ...)
    total_ms: Mapped[int] = mapped_column(BigInteger, default=0)
    max_ms: Mapped[int] = mapped_column(Integer, default=0)


class GatewaySample(Base):
    """A snapshot of the LiteLLM proxy's counters for one model group (the proxy forgets them when it restarts).

    The values grow until the proxy restarts; the dashboard shows the increase between snapshots.
    """

    __tablename__ = "gateway_samples"
    __table_args__ = (Index(None, "model_group", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    model_group: Mapped[str] = mapped_column(String(50))
    requests: Mapped[int] = mapped_column(BigInteger, default=0)  # attempts on this model, retries included
    failures: Mapped[int] = mapped_column(BigInteger, default=0)
    fallbacks: Mapped[int] = mapped_column(BigInteger, default=0)  # times this model was asked for and another answered
    input_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    latency_sum: Mapped[float] = mapped_column(Float, default=0.0)  # seconds, with latency_count requests
    latency_count: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
