"""Candidate parameter whitelist and hard-risk rejection (issue #10 contract v1)."""
from __future__ import annotations

import math

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode

LEARNABLE_KEYS = frozenset({
    "strategy_weights",
    "indicator_params",
    "regime_thresholds",
    "size_scale",
    "experience_summary",
    "sl_mult",
    "tp_mult",
})

# Shadow execution mode is operational metadata, not a learned strategy parameter.
OPERATIONAL_KEYS = frozenset({"mode"})

HARD_RISK_KEYS = frozenset({
    "max_daily_loss_pct",
    "max_position_size_pct",
    "max_position_pct",
    "max_single_risk_pct",
    "max_single_risk",
    "max_consecutive_losses",
    "leverage",
    "max_leverage",
    "max_leverage_crypto",
    "max_leverage_stock_token",
    "default_leverage",
    "default_leverage_crypto",
    "default_leverage_stock_token",
    "margin_mode",
    "margin_mode_default",
    "kill_switch",
    "kill_switch_paused",
    "must_stop_loss",
    "disable_stop_loss",
    "emergency_stop",
    "max_futures_margin_pct",
    "max_futures_gross_exposure_pct",
    "funding_rate_open_block",
    "min_confidence",
    "symbol_preference",
    "coin_preference",
    "币种偏好",
})

HARD_RISK_PREFIXES = (
    "max_daily_loss",
    "max_position",
    "max_single_risk",
    "leverage",
    "margin_mode",
    "kill_switch",
    "must_stop_loss",
)

DEFAULT_PARAMS: dict = {
    "strategy_weights": {},
    "indicator_params": {},
    "regime_thresholds": {},
    "size_scale": 1.0,
    "experience_summary": "",
    "sl_mult": 1.0,
    "tp_mult": 1.0,
}


def _is_hard_risk_key(key: str) -> bool:
    lowered = key.lower()
    if key in HARD_RISK_KEYS or lowered in HARD_RISK_KEYS:
        return True
    return any(lowered.startswith(prefix) for prefix in HARD_RISK_PREFIXES)


def _walk_keys(value, prefix: str = "") -> list[str]:
    keys: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            keys.append(str(k))
            keys.extend(_walk_keys(v, path))
    elif isinstance(value, list):
        for item in value:
            keys.extend(_walk_keys(item, prefix))
    return keys


def as_finite_float(value, key: str) -> float:
    """把参数转成有限 float。bool / NaN / Inf / 超大整数一律拒绝。"""
    if isinstance(value, bool) or value is None:
        raise ServiceException(
            f"{key} 必须是有限数值",
            error_code=ErrorCode.VALIDATION_ERROR,
            details={"reason_code": "params_not_whitelisted", "rejected_keys": [key]},
        )
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ServiceException(
            f"{key} 必须是有限数值",
            error_code=ErrorCode.VALIDATION_ERROR,
            details={"reason_code": "params_not_whitelisted", "rejected_keys": [key]},
        ) from None
    if not math.isfinite(number):
        raise ServiceException(
            f"{key} 必须是有限数值",
            error_code=ErrorCode.VALIDATION_ERROR,
            details={"reason_code": "params_not_whitelisted", "rejected_keys": [key]},
        )
    return number


def _reject_non_finite_tree(value, key: str) -> None:
    if isinstance(value, dict):
        for nested_key, nested in value.items():
            _reject_non_finite_tree(nested, f"{key}.{nested_key}")
        return
    if isinstance(value, list):
        for idx, item in enumerate(value):
            _reject_non_finite_tree(item, f"{key}[{idx}]")
        return
    if isinstance(value, bool):
        raise ServiceException(
            f"{key} 不能是布尔值",
            error_code=ErrorCode.VALIDATION_ERROR,
            details={"reason_code": "params_not_whitelisted", "rejected_keys": [key]},
        )
    if isinstance(value, (int, float)):
        as_finite_float(value, key)


def validate_candidate_params(params: dict | None) -> dict:
    """Reject non-whitelist and hard-risk keys. Return a shallow copy of params."""
    payload = dict(params or {})
    rejected: list[str] = []
    for key in payload:
        if key in LEARNABLE_KEYS or key in OPERATIONAL_KEYS:
            continue
        rejected.append(key)
    nested = _walk_keys(payload)
    for key in nested:
        if _is_hard_risk_key(key) or key in {"min_confidence", "币种偏好", "symbol_preference", "coin_preference"}:
            rejected.append(key)
    if rejected:
        uniq = sorted(set(rejected))
        raise ServiceException(
            f"候选参数不在白名单内: {', '.join(uniq)}",
            error_code=ErrorCode.VALIDATION_ERROR,
            details={"reason_code": "params_not_whitelisted", "rejected_keys": uniq},
        )

    if "mode" in payload and payload["mode"] not in {"mirror", "llm"}:
        raise ServiceException(
            "mode 仅允许 mirror 或 llm",
            error_code=ErrorCode.VALIDATION_ERROR,
            details={"reason_code": "params_not_whitelisted", "rejected_keys": ["mode"]},
        )

    if "size_scale" in payload:
        scale = as_finite_float(payload["size_scale"], "size_scale")
        if scale <= 0:
            raise ServiceException(
                "size_scale 必须大于 0",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "params_not_whitelisted", "rejected_keys": ["size_scale"]},
            )

    for mult_key in ("sl_mult", "tp_mult"):
        if mult_key not in payload:
            continue
        mult = as_finite_float(payload[mult_key], mult_key)
        if mult <= 0:
            raise ServiceException(
                f"{mult_key} 必须大于 0，且不能取消止损",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "stop_loss_required", "rejected_keys": [mult_key]},
            )

    for obj_key in ("strategy_weights", "indicator_params", "regime_thresholds"):
        if obj_key in payload and payload[obj_key] is not None:
            _reject_non_finite_tree(payload[obj_key], obj_key)

    if "experience_summary" in payload and payload["experience_summary"] is not None:
        if not isinstance(payload["experience_summary"], str):
            raise ServiceException(
                "experience_summary 必须是字符串",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "params_not_whitelisted", "rejected_keys": ["experience_summary"]},
            )

    for obj_key in ("strategy_weights", "indicator_params", "regime_thresholds"):
        if obj_key in payload and payload[obj_key] is not None and not isinstance(payload[obj_key], dict):
            raise ServiceException(
                f"{obj_key} 必须是对象",
                error_code=ErrorCode.VALIDATION_ERROR,
                details={"reason_code": "params_not_whitelisted", "rejected_keys": [obj_key]},
            )
    return payload


def merge_params(base: dict | None, overlay: dict | None) -> dict:
    merged = dict(DEFAULT_PARAMS)
    if base:
        merged.update({k: v for k, v in base.items() if k in LEARNABLE_KEYS or k in OPERATIONAL_KEYS})
    if overlay:
        merged.update({k: v for k, v in overlay.items() if k in LEARNABLE_KEYS or k in OPERATIONAL_KEYS})
    return merged


def param_changes(before: dict | None, after: dict | None) -> list[dict]:
    prev = merge_params(before, None)
    nxt = dict(after or {})
    changes = []
    for key in sorted(set(nxt) & LEARNABLE_KEYS):
        changes.append({"key": key, "before": prev.get(key), "after": nxt.get(key)})
    return changes
