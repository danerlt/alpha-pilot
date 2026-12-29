from __future__ import annotations

from pydantic import BaseModel


class LoopHeartbeatRead(BaseModel):
    last_ok_at: str | None = None
    interval_seconds: int
    stale_after_seconds: int
    age_seconds: int | None = None
    stale: bool


class StrategyLoopHeartbeatRead(LoopHeartbeatRead):
    last_result: str | None = None


class EngineHeartbeatRead(BaseModel):
    trading_mode: str
    engine_status: str
    checked_at: str
    position_monitor: LoopHeartbeatRead
    strategy_loop: StrategyLoopHeartbeatRead
    unavailable_reasons: list[str]
    grace_started_at: str
