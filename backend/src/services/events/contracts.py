"""Event contracts for the AlphaPilot bus (spec §3.3).

All events share a common EventEnvelope for transport. Each payload is its
own Pydantic model with a ClassVar `event_type` string; EVENT_TYPE_REGISTRY
maps the string back to the class for consumer-side deserialization.

V0.1 实际 publish 范围 (Plan 5 收口):
  - market.*       : candle.closed                      (MarketDataService)
  - factor.*       : indicators.computed                (strategy_pipeline worker)
                     factors.updated                    (strategy_pipeline worker)
                     regime.classified                  (strategy_pipeline worker)
  - decision.*     : decision.proposed                  (strategy_pipeline worker)
                     decision.progress / decision.complete (strategy_pipeline worker, handoff P1)
  - order.*        : order.submitted / order.filled / order.failed (OrderExecutor)
  - position.*     : position.opened / updated / closed (OrderExecutor / monitor)
  - trade.*        : trade.closed                       (OrderExecutor close)
  - risk.*         : risk.event.triggered               (ExecutionGuard / monitor)
  - manual.*       : manual.override                    (ManualOpsService)

V0.1.1+ 待补 publish (定义已存在, 等业务环节落地):
  - proposal.drafted              (需 PromptComposer 暴露 draft_id 给 worker)
  - decision.reviewed             (需 ReviewCritic 返回 review_id)
  - decision.degraded             (待 I11: ExecutionGuard DEGRADE 时发)
  - decision.rejected             (待 I11: ExecutionGuard REJECT 时发)
  - circuit_breaker.triggered     (KillSwitchService 触发熔断时发)
  - control.command               (Commands router 调用时发)

V0.3+ 占位 (尚未有发起方):
  - params.* / ops.*              (强化学习闭环)
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel

# ---------------------------------------------------------------------------
# Envelope (transport wrapper)
# ---------------------------------------------------------------------------

class EventEnvelope(BaseModel):
    """Transport envelope; payload is the serialized form of any _Event subclass."""

    event_id: str  # UUIDv7
    account_id: int = 1
    trading_mode: str = "testnet"
    occurred_at: datetime
    trace_id: str
    schema_version: int = 1
    event_type: str
    payload: dict[str, Any]


# ---------------------------------------------------------------------------
# Base marker for all event payload classes
# ---------------------------------------------------------------------------

class _Event(BaseModel):
    """Marker base. Subclasses override `event_type` ClassVar."""

    event_type: ClassVar[str] = "_unset"


# ---------------------------------------------------------------------------
# market.*
# ---------------------------------------------------------------------------

class CandleClosed(_Event):
    event_type: ClassVar[str] = "candle.closed"
    symbol: str
    timeframe: str
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


# ---------------------------------------------------------------------------
# factor.*
# ---------------------------------------------------------------------------

class IndicatorsComputed(_Event):
    event_type: ClassVar[str] = "indicators.computed"
    symbol: str
    timeframe: str
    open_time: datetime
    indicator_snapshot_id: int


class FactorsUpdated(_Event):
    event_type: ClassVar[str] = "factors.updated"
    symbol: str
    timeframe: str
    open_time: datetime
    factor_snapshot_id: int


class RegimeClassified(_Event):
    event_type: ClassVar[str] = "regime.classified"
    symbol: str
    timeframe: str
    open_time: datetime
    regime: Literal["trending_up", "trending_down", "ranging", "chaotic"]
    confidence: float


# ---------------------------------------------------------------------------
# decision.*
# ---------------------------------------------------------------------------

class ProposalDrafted(_Event):
    event_type: ClassVar[str] = "proposal.drafted"
    proposal_draft_id: int
    symbol: str
    timeframe: str
    template_id: int | None = None


class DecisionProposed(_Event):
    event_type: ClassVar[str] = "decision.proposed"
    decision_id: int
    symbol: str
    timeframe: str
    action: Literal["OPEN_LONG", "CLOSE_LONG", "HOLD"]
    confidence: float
    source: Literal["ai_trader", "program_trader", "shadow", "manual"]
    strategy_mode: str | None = None
    is_fallback: bool = False


class DecisionReviewed(_Event):
    event_type: ClassVar[str] = "decision.reviewed"
    decision_id: int
    review_id: int
    result: Literal["approve", "adjust", "reject"]


class DecisionDegraded(_Event):
    event_type: ClassVar[str] = "decision.degraded"
    decision_id: int
    original_action: str
    modified_action: str
    reason: str


class DecisionRejected(_Event):
    event_type: ClassVar[str] = "decision.rejected"
    decision_id: int
    reason: str


class DecisionProgress(_Event):
    """决策管道阶段进度 (handoff 3.3) — 前端 StreamingDecision 逐段点亮。"""

    event_type: ClassVar[str] = "decision.progress"
    stage: Literal["snapshot", "reasoning", "guard", "verdict", "execute"]
    status: Literal["start", "done", "fail"]
    symbol: str
    timeframe: str
    decision_id: int | None = None
    detail: dict[str, Any] | None = None


class DecisionComplete(_Event):
    """决策管道完整结束 (handoff 3.3) — 前端展开完整决策卡。"""

    event_type: ClassVar[str] = "decision.complete"
    decision_id: int
    symbol: str
    timeframe: str
    action: Literal["OPEN_LONG", "CLOSE_LONG", "SKIP"]
    proposal_action: str
    confidence: float
    guard_result: Literal["PASS", "REJECT", "DEGRADE"]
    guard_reason: str
    regime: str
    is_fallback: bool = False
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    position_size_pct: float | None = None


# ---------------------------------------------------------------------------
# order.*
# ---------------------------------------------------------------------------

class OrderSubmitted(_Event):
    event_type: ClassVar[str] = "order.submitted"
    order_id: int
    symbol: str
    side: Literal["BUY", "SELL"]
    order_type: Literal["MARKET", "LIMIT"]
    quantity: float
    price: float | None = None
    trace_id: str


class OrderFilled(_Event):
    event_type: ClassVar[str] = "order.filled"
    order_id: int
    symbol: str
    filled_quantity: float
    avg_fill_price: float


class OrderFailed(_Event):
    event_type: ClassVar[str] = "order.failed"
    order_id: int
    reason: str


# ---------------------------------------------------------------------------
# position.*
# ---------------------------------------------------------------------------

class PositionOpened(_Event):
    event_type: ClassVar[str] = "position.opened"
    position_id: int
    symbol: str
    quantity: float
    entry_price: float
    stop_loss: float
    take_profit: float | None = None


class PositionUpdated(_Event):
    event_type: ClassVar[str] = "position.updated"
    position_id: int
    current_price: float
    unrealized_pnl: float
    unrealized_pnl_pct: float


class PositionClosed(_Event):
    event_type: ClassVar[str] = "position.closed"
    position_id: int
    exit_price: float
    exit_reason: str


# ---------------------------------------------------------------------------
# trade.*
# ---------------------------------------------------------------------------

class TradeClosed(_Event):
    event_type: ClassVar[str] = "trade.closed"
    trade_id: int
    symbol: str
    pnl: float
    pnl_pct: float
    exit_reason: str


# ---------------------------------------------------------------------------
# risk.*
# ---------------------------------------------------------------------------

class RiskState(_Event):
    """风控状态快照 (webapp 架构 B2) — 顶栏胶囊/HALTED 联动的实时驱动。"""

    event_type: ClassVar[str] = "risk.state"
    state: Literal["OK", "WARN", "HALTED"]
    day_loss_pct: float
    positions_pct: float
    regime: str | None = None
    unrealized_loss_pct: float = 0.0
    equity_drawdown_pct: float = 0.0
    reconciliation_blocked: bool = False
    unprotected_positions_count: int = 0


class RiskEventTriggered(_Event):
    event_type: ClassVar[str] = "risk.event.triggered"
    risk_event_id: int
    event_subtype: str
    severity: Literal["info", "warn", "critical"] = "warn"
    symbol: str | None = None


class CircuitBreakerTriggered(_Event):
    event_type: ClassVar[str] = "circuit_breaker.triggered"
    reason: str


class LabUpdate(_Event):
    """实验室候选状态变化 (handoff 3.5/3.9): 影子进度/promote/自动回滚。"""

    event_type: ClassVar[str] = "lab.update"
    candidate_id: int
    stage: Literal["QUEUED", "SHADOW", "CANARY", "LIVE", "ROLLED_BACK", "RETIRED"]
    reason: str | None = None


class ManualOverride(_Event):
    event_type: ClassVar[str] = "manual.override"
    operator_user_id: int
    action: str
    target: str
    reason: str | None = None


# ---------------------------------------------------------------------------
# account.*
# ---------------------------------------------------------------------------

class AccountSnapshotTaken(_Event):
    """账户权益快照落库 (webapp 架构 B2) — 驱动前端权益曲线实时生长。"""

    event_type: ClassVar[str] = "account.snapshot"
    total_balance_usdt: float
    available_balance_usdt: float
    unrealized_pnl: float
    daily_pnl: float
    daily_pnl_pct: float
    snapshot_at: datetime


# ---------------------------------------------------------------------------
# task.* — 异步任务状态流转 (task_requests 三层持久化的实时层, spec §4.9.1)
# ---------------------------------------------------------------------------

class TaskStatusChanged(_Event):
    event_type: ClassVar[str] = "task.status_changed"
    task_id: int
    task_type: str
    status: str  # RUNNING|SUCCESS|FAILED
    error_message: str | None = None


# ---------------------------------------------------------------------------
# control.* — commands from Control Plane to Execution Core
# ---------------------------------------------------------------------------

class ControlCommand(_Event):
    event_type: ClassVar[str] = "control.command"
    command: Literal[
        "pause_trading", "resume_trading",
        "close_position", "close_all", "unlock_breaker",
    ]
    operator_user_id: int
    target_position_id: int | None = None
    reason: str | None = None


# ---------------------------------------------------------------------------
# learn.* — V0.3+ (defined for forward compat)
# ---------------------------------------------------------------------------

class ParamsCandidateProposed(_Event):
    event_type: ClassVar[str] = "params.candidate.proposed"
    parameter_version_id: int


class ParamsCandidateValidated(_Event):
    event_type: ClassVar[str] = "params.candidate.validated"
    parameter_version_id: int
    validation_summary: dict[str, Any]


class ParamsApplied(_Event):
    event_type: ClassVar[str] = "params.applied"
    parameter_version_id: int


class ParamsRolledBack(_Event):
    event_type: ClassVar[str] = "params.rolled_back"
    parameter_version_id: int
    reason: str


# ---------------------------------------------------------------------------
# ops.* — V0.3+
# ---------------------------------------------------------------------------

class OpsDiagnosis(_Event):
    event_type: ClassVar[str] = "ops.diagnosis"
    diagnosis_id: int
    severity: Literal["info", "warn", "critical"]


class OpsHeartbeat(_Event):
    event_type: ClassVar[str] = "ops.heartbeat"
    service: str
    uptime_seconds: int


# ---------------------------------------------------------------------------
# Registry — consumers use this to parse envelopes back into typed events
# ---------------------------------------------------------------------------

def _all_event_classes() -> list[type[_Event]]:
    return [
        CandleClosed,
        IndicatorsComputed, FactorsUpdated, RegimeClassified,
        ProposalDrafted, DecisionProposed, DecisionReviewed,
        DecisionDegraded, DecisionRejected,
        DecisionProgress, DecisionComplete,
        OrderSubmitted, OrderFilled, OrderFailed,
        PositionOpened, PositionUpdated, PositionClosed,
        TradeClosed,
        RiskState, RiskEventTriggered, CircuitBreakerTriggered, ManualOverride,
        LabUpdate,
        AccountSnapshotTaken,
        TaskStatusChanged,
        ControlCommand,
        ParamsCandidateProposed, ParamsCandidateValidated,
        ParamsApplied, ParamsRolledBack,
        OpsDiagnosis, OpsHeartbeat,
    ]


EVENT_TYPE_REGISTRY: dict[str, type[_Event]] = {
    cls.event_type: cls for cls in _all_event_classes()
}
