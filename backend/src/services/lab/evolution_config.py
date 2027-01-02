"""Configurable evolution thresholds (Q2–Q6). Changes are audited."""
from __future__ import annotations

import math
from copy import deepcopy
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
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
    "history_min_candles": 120,
    "history_is_ratio": 0.70,
    "history_oos_min_trades": 5,
    "history_oos_min_net_return": 0.0,
    "history_oos_max_dd_abs": 0.20,
    "history_oos_trimmed_loss_max": 0.02,
    "history_funding_rate_8h": 0.0001,
}

THRESHOLD_BOUNDS: dict[str, tuple[float, float]] = {
    "history_min_candles": (60, 1000),
    "history_is_ratio": (0.50, 0.85),
    "history_oos_min_trades": (3, 200),
    "history_oos_min_net_return": (-0.05, 0.50),
    "history_oos_max_dd_abs": (0.05, 0.35),
    "history_max_dd_rel": (0.0, 0.50),
    "history_oos_trimmed_loss_max": (0.0, 0.10),
    "history_funding_rate_8h": (0.0, 0.005),
}
INTEGER_THRESHOLD_KEYS = frozenset({"history_min_candles", "history_oos_min_trades"})


def _validate_threshold_patch(patch: dict[str, Any]) -> None:
    for key, (lo, hi) in THRESHOLD_BOUNDS.items():
        if key not in patch:
            continue
        raw = patch[key]
        if isinstance(raw, bool) or raw is None:
            raise ServiceException(
                f"{key} 必须是有限数值",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "threshold_out_of_bounds", "key": key},
            )
        try:
            number = float(raw)
        except (TypeError, ValueError, OverflowError):
            raise ServiceException(
                f"{key} 必须是有限数值",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "threshold_out_of_bounds", "key": key},
            ) from None
        if not math.isfinite(number) or number < lo or number > hi:
            raise ServiceException(
                f"{key} 超出允许范围 [{lo}, {hi}]",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "threshold_out_of_bounds", "key": key, "min": lo, "max": hi},
            )
        if key in INTEGER_THRESHOLD_KEYS and number != int(number):
            raise ServiceException(
                f"{key} 必须是整数",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "threshold_out_of_bounds", "key": key},
            )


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
    _validate_threshold_patch(patch)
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
