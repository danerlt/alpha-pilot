"""Configurable evolution thresholds (Q2–Q6). Changes are audited."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models.audit_log import AuditLog
from src.models.system_setting import SystemSetting

DEFAULT_THRESHOLDS: dict[str, Any] = {
    "history_min_trades": 30,
    "history_min_days": 14,
    "history_max_dd_rel": 0.20,
    "history_fee_rate": 0.001,
    "history_slippage": 0.0005,
    "shadow_min_progress": 0.60,
    "shadow_min_decisions": 10,
    "canary_min_days": 7,
    "canary_min_trades": 10,
    "canary_size_scale_cap": 0.20,
    "cycle_days": 7,
    "cycle_min_new_closes": 20,
    "cycle_max_candidates": 3,
    "rollback_daily_loss_fraction": 0.80,
    "rollback_window_days": 7,
    "rollback_underperform_fraction": 0.20,
    "degrade_size_scale_mult": 0.50,
}


def _setting_key(trading_mode: str, suffix: str) -> str:
    return f"evolution.{trading_mode}.{suffix}"


def get_thresholds(session: Session, trading_mode: str) -> dict[str, Any]:
    row = (
        session.execute(
            select(SystemSetting)
            .where(SystemSetting.key == _setting_key(trading_mode, "thresholds"))
        )
        .scalars()
        .first()
    )
    merged = deepcopy(DEFAULT_THRESHOLDS)
    if row is not None and isinstance(row.value_json, dict):
        merged.update(row.value_json)
    return merged


def update_thresholds(
    session: Session, *, trading_mode: str, patch: dict[str, Any], user_id: int, reason: str = "",
) -> dict[str, Any]:
    before = get_thresholds(session, trading_mode)
    after = deepcopy(before)
    after.update(patch)
    key = _setting_key(trading_mode, "thresholds")
    row = (
        session.execute(select(SystemSetting).where(SystemSetting.key == key))
        .scalars()
        .first()
    )
    if row is None:
        session.add(SystemSetting(key=key, value_json=after, description="evolution thresholds"))
    else:
        row.value_json = after
    session.add(AuditLog(
        account_id=1, user_id=user_id, action="evolution_thresholds_update",
        resource_type="evolution", resource_id=trading_mode,
        before_json=before, after_json={"thresholds": after, "reason": reason or None},
    ))
    session.flush()
    return after


def get_state_row(session: Session, trading_mode: str, suffix: str) -> SystemSetting | None:
    return (
        session.execute(
            select(SystemSetting)
            .where(SystemSetting.key == _setting_key(trading_mode, suffix))
        )
        .scalars()
        .first()
    )


def upsert_state(session: Session, trading_mode: str, suffix: str, value: Any, description: str = "") -> SystemSetting:
    key = _setting_key(trading_mode, suffix)
    row = get_state_row(session, trading_mode, suffix)
    if row is None:
        row = SystemSetting(key=key, value_json=value, description=description or key)
        session.add(row)
    else:
        row.value_json = value
    session.flush()
    return row
