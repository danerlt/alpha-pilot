"""Command 域 Schema — /api/commands/* 手动操作 / KillSwitch 入参。

危险操作要求 body.confirmation 字段防误触 (close-all)。
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, field_validator


class CloseAllCreate(BaseModel):
    """POST /api/commands/close-all 入参 — 必须 confirmation == 'CLOSE ALL'."""
    confirmation: str
    reason: str
    account_id: int = 1
    trading_mode: str = "testnet"


class ClosePositionCreate(BaseModel):
    """POST /api/commands/close-position/{id} 入参."""
    reason: str
    quantity: float | None = None


class EmergencyStopCreate(BaseModel):
    """POST /api/commands/emergency-stop 入参。cancel_open_orders 必填且必须是 JSON 布尔。"""
    model_config = ConfigDict(strict=False)
    confirmation: str
    reason: str
    cancel_open_orders: bool

    @field_validator("cancel_open_orders", mode="before")
    @classmethod
    def _strict_bool(cls, value):
        if not isinstance(value, bool):
            raise ValueError("cancel_open_orders 必须是布尔值")
        return value


class ResumeCreate(BaseModel):
    """POST /api/commands/resume 入参; 急停后只允许人工恢复, 需二次确认。"""
    reason: str
    confirmation: str


class ResolveBreakerCreate(BaseModel):
    """POST /api/commands/resolve-breaker/{id} 入参."""
    reason: str
    confirmation: str | None = None


class PauseCreate(BaseModel):
    """POST /api/commands/pause | /resume 入参 (resume 复用同 schema)."""
    reason: str
