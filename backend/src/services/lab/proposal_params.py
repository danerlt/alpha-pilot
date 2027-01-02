"""提案可学习参数白名单校验。只允许 6 个数值/对象键，禁止模型自评与硬风控。"""
from __future__ import annotations

import math
from typing import Any

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
from src.services.agent.trading_agent_spec import CODE_MARKERS, FORBIDDEN_KEYS, PATH_RE
from src.services.lab.whitelist import (
    HARD_RISK_KEYS,
    _is_hard_risk_key,
    _walk_keys,
    as_finite_float,
)

PROPOSAL_PARAM_KEYS = frozenset({
    "indicator_params", "strategy_weights", "regime_thresholds", "size_scale", "sl_mult", "tp_mult",
})
SELF_EVAL_KEYS = frozenset({"score", "approved", "passed", "auto_promote", "promote"})
INDICATOR_BOUNDS = {
    "ema_fast": ("int", 5, 50, 20),
    "ema_slow": ("int", 10, 100, 50),
    "rsi_period": ("int", 5, 30, 14),
    "atr_period": ("int", 5, 30, 14),
    "rsi_long_max": ("float", 50.0, 90.0, 70.0),
    "rsi_short_min": ("float", 10.0, 50.0, 30.0),
}
REGIME_BOUNDS = {
    "min_volatility": ("float", 0.0, 0.20, 0.0),
    "max_volatility": ("float", 0.005, 0.50, 0.15),
    "min_trend_gap_pct": ("float", 0.0, 0.10, 0.001),
}
WEIGHT_BOUNDS = {
    "trend": ("float", 0.0, 1.0, 1.0),
    "momentum": ("float", 0.0, 1.0, 1.0),
}


def _reject(message: str, rejected: list[str]) -> None:
    raise ServiceException(
        message, error_code=ErrorCode.VALIDATION_ERROR,
        details={"reason_code": "params_not_whitelisted", "rejected_keys": sorted(set(rejected))},
    )


def _as_int(value: Any, key: str, lo: int, hi: int) -> int:
    number = as_finite_float(value, key)
    if number != int(number):
        _reject(f"{key} 必须是整数", [key])
    ivalue = int(number)
    if ivalue < lo or ivalue > hi:
        _reject(f"{key} 超出允许范围 [{lo}, {hi}]", [key])
    return ivalue


def _as_bounded_float(value: Any, key: str, lo: float, hi: float) -> float:
    number = as_finite_float(value, key)
    if number < lo or number > hi:
        _reject(f"{key} 超出允许范围 [{lo}, {hi}]", [key])
    return number


def _validate_object(raw: Any, key: str, bounds: dict[str, tuple]) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        _reject(f"{key} 必须是对象", [key])
    unknown = [str(item) for item in raw if str(item) not in bounds]
    if unknown:
        _reject(f"{key} 含未允许子键: {', '.join(unknown)}", unknown)
    out: dict[str, Any] = {}
    for sub_key, spec in bounds.items():
        if sub_key not in raw:
            continue
        kind, lo, hi, _default = spec
        if kind == "int":
            out[sub_key] = _as_int(raw[sub_key], f"{key}.{sub_key}", int(lo), int(hi))
        else:
            out[sub_key] = _as_bounded_float(raw[sub_key], f"{key}.{sub_key}", float(lo), float(hi))
    return out


def _scan_forbidden(payload: dict[str, Any]) -> list[str]:
    rejected: list[str] = []
    for key in _walk_keys(payload):
        lowered = key.lower()
        if key in FORBIDDEN_KEYS or lowered in FORBIDDEN_KEYS or key in HARD_RISK_KEYS or _is_hard_risk_key(key):
            rejected.append(key)
        if key in SELF_EVAL_KEYS or lowered in SELF_EVAL_KEYS:
            rejected.append(key)
        if key in {"experience_summary", "mode"}:
            rejected.append(key)
    blob = str(payload)
    lowered_blob = blob.lower()
    if any(marker in lowered_blob for marker in CODE_MARKERS) or PATH_RE.search(blob):
        rejected.append("code_or_path")
    return rejected


def validate_proposal_params(raw: dict | None) -> dict[str, Any]:
    """校验提案参数。任意字段非法则整份拒绝，不落库。"""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        _reject("proposed_params 必须是对象", ["proposed_params"])
    payload = dict(raw)
    rejected = _scan_forbidden(payload)
    extra = [key for key in payload if key not in PROPOSAL_PARAM_KEYS]
    rejected.extend(extra)
    if rejected:
        _reject(f"提案参数不在白名单内: {', '.join(sorted(set(rejected)))}", rejected)

    clean: dict[str, Any] = {}
    if "indicator_params" in payload:
        clean["indicator_params"] = _validate_object(payload["indicator_params"], "indicator_params", INDICATOR_BOUNDS)
        ema_fast = clean["indicator_params"].get("ema_fast", 20)
        ema_slow = clean["indicator_params"].get("ema_slow", 50)
        if ema_fast >= ema_slow:
            _reject("ema_fast 必须小于 ema_slow", ["indicator_params.ema_fast", "indicator_params.ema_slow"])
    if "regime_thresholds" in payload:
        clean["regime_thresholds"] = _validate_object(payload["regime_thresholds"], "regime_thresholds", REGIME_BOUNDS)
        min_vol = clean["regime_thresholds"].get("min_volatility", 0.0)
        max_vol = clean["regime_thresholds"].get("max_volatility", 0.15)
        if min_vol >= max_vol:
            _reject("min_volatility 必须小于 max_volatility", ["regime_thresholds.min_volatility", "regime_thresholds.max_volatility"])
    if "strategy_weights" in payload:
        clean["strategy_weights"] = _validate_object(payload["strategy_weights"], "strategy_weights", WEIGHT_BOUNDS)
        for weight_key, weight_val in clean["strategy_weights"].items():
            if weight_val < 0:
                _reject("策略权重不能为负", [f"strategy_weights.{weight_key}"])
    if "size_scale" in payload:
        scale = as_finite_float(payload["size_scale"], "size_scale")
        if scale <= 0.0 or scale > 1.0:
            _reject("size_scale 必须落在 (0.0, 1.0]", ["size_scale"])
        clean["size_scale"] = scale
    if "sl_mult" in payload:
        clean["sl_mult"] = _as_bounded_float(payload["sl_mult"], "sl_mult", 0.5, 5.0)
    if "tp_mult" in payload:
        clean["tp_mult"] = _as_bounded_float(payload["tp_mult"], "tp_mult", 0.5, 10.0)
    return clean


def merge_proposal_params(base: dict[str, Any], overlay: dict[str, Any] | None) -> dict[str, Any]:
    """标量覆盖；嵌套 dict 按单层键深合并，保留底座未改动子键。"""
    merged = dict(base or {})
    for key, value in (overlay or {}).items():
        if key in {"indicator_params", "strategy_weights", "regime_thresholds"} and isinstance(value, dict):
            current = merged.get(key) if isinstance(merged.get(key), dict) else {}
            merged[key] = {**(current or {}), **value}
        else:
            merged[key] = value
    return merged


def params_diff(before: dict[str, Any] | None, after: dict[str, Any] | None) -> list[dict[str, Any]]:
    prev = dict(before or {})
    nxt = dict(after or {})
    rows = []
    for key in sorted(PROPOSAL_PARAM_KEYS):
        if key not in nxt and key not in prev:
            continue
        rows.append({"key": key, "before": prev.get(key), "after": nxt.get(key, prev.get(key))})
    return rows


def strip_self_eval(payload: dict[str, Any]) -> dict[str, Any]:
    """剥离模型自评键；若剥离前存在这些键，调用方仍应拒绝整份提案。"""
    return {key: value for key, value in payload.items() if str(key).lower() not in SELF_EVAL_KEYS}


def contains_self_eval(payload: Any) -> bool:
    if isinstance(payload, dict):
        for key, value in payload.items():
            if str(key).lower() in SELF_EVAL_KEYS:
                return True
            if contains_self_eval(value):
                return True
    elif isinstance(payload, list):
        return any(contains_self_eval(item) for item in payload)
    return False


def finite_or_none(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None
