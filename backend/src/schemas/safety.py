"""Issue #30 启动向导 / 对账 / 浮亏风控 API 模型。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class OnboardingCheckItemOut(BaseModel):
    check_key: str
    level: Literal["PASS", "WARNING", "BLOCKING"]
    reason: str


class OnboardingSummaryOut(BaseModel):
    trading_mode: str
    status: str
    completed: bool
    completed_at: str | None = None
    last_check_passed: bool


class OnboardingStatusOut(BaseModel):
    id: int
    account_id: int
    trading_mode: str
    status: str
    completed_at: str | None = None
    completed_by_user_id: int | None = None
    last_verified_at: str | None = None
    last_verified_by_user_id: int | None = None
    last_check_passed: bool
    last_check_snapshot_json: dict | None = None
    checklist_ack_json: dict | None = None
    checks: list[OnboardingCheckItemOut] = Field(default_factory=list)
    can_complete: bool = False


class OnboardingSelfCheckRequest(BaseModel):
    pass


class OnboardingChecklistAck(BaseModel):
    ack_trading_mode_verified: bool
    ack_hard_limits_reviewed: bool
    ack_stop_loss_boundary_understood: bool
    ack_manual_recovery_required: bool

    @field_validator(
        "ack_trading_mode_verified",
        "ack_hard_limits_reviewed",
        "ack_stop_loss_boundary_understood",
        "ack_manual_recovery_required",
        mode="before",
    )
    @classmethod
    def _strict_bool(cls, value):
        if not isinstance(value, bool):
            raise ValueError("确认清单项必须是布尔值")
        return value


class OnboardingSymbolScopeItem(BaseModel):
    symbol: str
    market_type: str
    enabled: bool | None = None
    max_position_size_pct: float | None = None


class OnboardingCompleteRequest(BaseModel):
    confirmation: str
    checklist_ack: OnboardingChecklistAck
    ack_mainnet_real_funds: bool | None = None
    enabled_symbols: list[OnboardingSymbolScopeItem] | None = None
    reason: str | None = None


class ReconciliationRunRead(BaseModel):
    id: int
    account_id: int
    trading_mode: str
    trigger_source: str
    triggered_by_user_id: int | None = None
    dry_run: bool
    status: str
    severity: str
    discrepancy_count: int
    critical_count: int
    summary_json: dict | None = None
    resolved: bool
    resolved_by_user_id: int | None = None
    resolved_at: str | None = None
    resolve_reason: str | None = None
    started_at: str
    finished_at: str | None = None
    error_message: str | None = None


class ReconciliationItemRead(BaseModel):
    id: int
    run_id: int
    account_id: int
    trading_mode: str
    category: str
    symbol: str
    market_type: str
    discrepancy_type: str
    severity: str
    local_snapshot_json: dict | None = None
    exchange_snapshot_json: dict | None = None
    delta_qty: float | None = None
    delta_notional_usdt: float | None = None
    auto_action: str
    detail: str


class ReconciliationRunDetailOut(BaseModel):
    run: ReconciliationRunRead
    items: list[ReconciliationItemRead]


class ReconciliationTriggerRequest(BaseModel):
    dry_run: bool = False


class ReconciliationAckRequest(BaseModel):
    confirmation: str
    reason: str


class ReconciliationAckOut(BaseModel):
    run_id: int
    resolved: bool
    reverify_run_id: int | None = None
    resolved_at: str | None = None


class UnrealizedPnlRiskOut(BaseModel):
    trading_mode: str
    max_single_futures_loss_pct: float
    max_single_spot_loss_pct: float
    total_unrealized_loss_pct: float
    total_equity_drawdown_pct: float
    max_futures_isolated_unrealized_loss_pct: float
    max_spot_unrealized_loss_pct: float
    max_total_unrealized_loss_pct: float
    max_total_equity_drawdown_pct: float
    hard_max_futures_isolated_unrealized_loss_pct: float = 0.50
    hard_max_spot_unrealized_loss_pct: float = 0.15
    hard_max_total_unrealized_loss_pct: float = 0.05
    hard_max_total_equity_drawdown_pct: float = 0.10
    state: str
    market_data_stale: bool
    breaker_active: bool
    active_breaker_event_id: int | None = None


class ResolveBreakerOut(BaseModel):
    risk_event_id: int
    resolved: bool
    event_type: str | None = None
