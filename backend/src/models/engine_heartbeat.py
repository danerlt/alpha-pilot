from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class EngineHeartbeat(Base):
    __tablename__ = "engine_heartbeats"
    __table_args__ = (UniqueConstraint("trading_mode", name="uq_engine_heartbeats_trading_mode"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    trading_mode: Mapped[str] = mapped_column(String(10), nullable=False)
    grace_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    position_monitor_last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    strategy_loop_last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    strategy_loop_last_result: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_engine_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    unavailable_alert_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
