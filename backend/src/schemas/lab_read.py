"""lab 域响应模型 (handoff 3.5 + issue #10 contract v1)。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class LabCandidateRead(BaseModel):
    id: int
    name: str
    description: str | None = None
    source: str
    stage: str
    params: dict[str, Any]
    shadow_progress: float
    shadow_days_target: int
    shadow_started_at: str | None = None
    promote_eligible: bool
    promote_blocked_reason: str | None = None
    metrics: dict[str, Any]
    rollback_reason: str | None = None
    created_at: str | None = None
    history_status: str | None = None
    history_result: dict[str, Any] | None = None
    history_checked_at: str | None = None
    base_version_id: int | None = None
    applied_version_id: int | None = None
    evidence_json: dict[str, Any] | None = None
    param_changes: list[dict[str, Any]] | None = None
    sample_scope: dict[str, Any] | None = None
    sample_count: int | None = None
    generated_at: str | None = None
    agent_version_id: int | None = None


class LabHistoryItemRead(BaseModel):
    action: str
    candidate_id: int | None = None
    candidate_name: str | None = None
    stage: str | None = None
    reason: str | None = None
    operator: str
    at: str | None = None


class LabLearningRecordRead(BaseModel):
    id: int
    trade_id: int
    symbol: str
    asset_class: str | None = None
    market_type: str | None = None
    position_side: str | None = None
    trading_mode: str
    regime_at_open: str | None = None
    regime_at_close: str | None = None
    reasoning_text: str | None = None
    reasoning_missing: bool
    pnl: float | None = None
    pnl_pct: float | None = None
    funding_fee_pnl: float | None = None
    pnl_includes_funding: bool
    exit_reason: str | None = None
    parameter_version_id: int | None = None
    decision_id: int | None = None
    opened_at: str | None = None
    closed_at: str | None = None


class LabVersionRead(BaseModel):
    version_id: int
    trading_mode: str
    slot: str | None = None
    change_type: str
    changes: list[dict[str, Any]]
    previous_version_id: int | None = None
    applied_at: str | None = None
    rolled_back_at: str | None = None
    trigger_source: str | None = None
    approved_by: str | None = None
    candidate_id: int | None = None
    canary_scope: dict[str, Any] | None = None
    is_current_live: bool
    is_current_canary: bool


class LabActiveVersionsRead(BaseModel):
    trading_mode: str
    live: LabVersionRead | None = None
    canary: LabVersionRead | None = None


class LabBacktestRunRead(BaseModel):
    id: int
    trading_mode: str
    owner_user_id: int | None = None
    candidate_id: int | None = None
    agent_version_id: int | None = None
    symbols: list[str]
    market_types: list[str]
    timeframe: str
    passed: bool
    failure_reason: str | None = None
    evaluation_scope: str
    candles_fingerprint: str | None = None
    created_by: int | None = None
    created_at: str | None = None
    params_snapshot: dict[str, Any] | None = None
    baseline_params: dict[str, Any] | None = None
    thresholds_snapshot: dict[str, Any] | None = None
    is_window: dict[str, Any] | None = None
    oos_window: dict[str, Any] | None = None
    is_metrics: dict[str, Any] | None = None
    oos_metrics: dict[str, Any] | None = None
    baseline_oos_metrics: dict[str, Any] | None = None
    per_slice_results: list[dict[str, Any]] | None = None
    survivorship_note: str | None = None
    evidence_limitations: list[Any] | None = None
    code_commit_sha: str | None = None
    validation_mode: str | None = None
    oos_validated: bool | None = None
    evaluation_scope_note: str | None = None
    reason: str | None = None
    failure_reasons: list[str] | None = None
    backtest_run_id: int | None = None
    oos_net_return_pct: float | None = None
    oos_max_drawdown_pct: float | None = None
    per_slice_results_json: list[dict[str, Any]] | None = None


class LabEvolutionStatusRead(BaseModel):
    state: str
    paused_at: str | None = None
    paused_by: str | None = None
    pause_reason: str | None = None
    last_cycle_at: str | None = None
    last_cycle_result: str | None = None
    trading_mode: str
