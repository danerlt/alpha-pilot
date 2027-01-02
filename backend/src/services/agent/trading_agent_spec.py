"""交易智能体草稿规格校验、规范化、哈希与服务端 Diff。"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
from src.services.lab.whitelist import (
    DEFAULT_PARAMS,
    HARD_RISK_KEYS,
    LEARNABLE_KEYS,
    _is_hard_risk_key,
    _walk_keys,
)

ALLOWED_SYMBOLS = frozenset({"BTCUSDT", "ETHUSDT"})
ALLOWED_MARKET_TYPES = frozenset({"spot", "futures"})
ALLOWED_TIMEFRAMES = frozenset({"1m", "5m", "15m", "1h", "4h", "1d"})
READ_ONLY_TOOLS = frozenset({
    "get_positions", "get_risk_state", "get_decisions", "get_decision", "get_market_ticker", "get_experiences",
})
SPEC_FIELDS = ("name", "prompt", "thesis", "symbols", "market_types", "timeframe", "tools", "capital_quota", "memory")
FORBIDDEN_KEYS = frozenset({
    "trading_mode", "leverage", "max_leverage", "margin_mode", "margin_mode_default",
    "promote", "rollback", "start_shadow", "canary", "live", "code", "source_code",
    "file", "filepath", "file_path", "path", "script", "exec", "eval", "params_json",
    "max_position_size_pct", "max_futures_margin_pct", "max_futures_gross_exposure_pct",
}) | HARD_RISK_KEYS
CODE_MARKERS = ("```", "def ", "class ", "import ", "from ", "eval(", "exec(", "__import__", ".py", "backend/", "/etc/")
PATH_RE = re.compile(r"(^|[\s\"'])(/|\\\\|[A-Za-z]:\\\\|backend/|src/|webapp/)")


def empty_spec() -> dict[str, Any]:
    return {
        "name": "", "prompt": "", "thesis": "", "symbols": [], "market_types": [],
        "timeframe": "", "tools": [], "capital_quota": None, "memory": "",
    }


def spec_from_version(version: Any | None) -> dict[str, Any]:
    if version is None:
        return empty_spec()
    quota = version.capital_quota
    return {
        "name": "",
        "prompt": version.prompt or "",
        "thesis": version.thesis or "",
        "symbols": list(version.symbols or []),
        "market_types": list(version.market_types or []),
        "timeframe": version.timeframe or "",
        "tools": list(version.tools or []),
        "capital_quota": float(quota) if quota is not None else None,
        "memory": "",
    }


def _reject(message: str, rejected: list[str]) -> None:
    raise ServiceException(
        message, error_code=ErrorCode.VALIDATION_ERROR,
        details={"reason_code": "draft_rejected", "rejected_fields": sorted(set(rejected))},
    )


def _collect_keys(value: Any) -> list[str]:
    keys: list[str] = []
    if isinstance(value, dict):
        for key, nested in value.items():
            keys.append(str(key))
            keys.extend(_collect_keys(nested))
    elif isinstance(value, list):
        for item in value:
            keys.extend(_collect_keys(item))
    return keys


def _scan_forbidden(payload: dict[str, Any]) -> list[str]:
    rejected: list[str] = []
    for key in _collect_keys(payload):
        lowered = key.lower()
        if key in FORBIDDEN_KEYS or lowered in FORBIDDEN_KEYS or _is_hard_risk_key(key):
            rejected.append(key)
    for key in _walk_keys(payload):
        if _is_hard_risk_key(key):
            rejected.append(key)
    return rejected


def _looks_like_code_or_path(text: str) -> bool:
    lowered = text.lower()
    if any(marker in lowered for marker in CODE_MARKERS):
        return True
    return bool(PATH_RE.search(text))


def validate_and_normalize_spec(raw: dict[str, Any] | None) -> dict[str, Any]:
    """校验草稿规格。出现代码、硬风控、杠杆、trading_mode 或非 BTC/ETH 时整份拒绝。"""
    if not isinstance(raw, dict):
        _reject("草稿规格必须是对象", ["spec"])
    payload = dict(raw)
    rejected = _scan_forbidden(payload)
    if rejected:
        _reject(f"草稿包含禁止字段: {', '.join(sorted(set(rejected)))}", rejected)

    name = str(payload.get("name") or "").strip()
    prompt = str(payload.get("prompt") or "")
    thesis = str(payload.get("thesis") or "")
    memory = str(payload.get("memory") or "")
    for field, text in (("prompt", prompt), ("thesis", thesis), ("memory", memory), ("name", name)):
        if text and _looks_like_code_or_path(text):
            rejected.append(field)
    if rejected:
        _reject(f"草稿包含代码或文件路径: {', '.join(sorted(set(rejected)))}", rejected)

    symbols_raw = payload.get("symbols") or []
    if not isinstance(symbols_raw, list) or not symbols_raw:
        _reject("symbols 必须是非空数组", ["symbols"])
    symbols = [str(item).upper() for item in symbols_raw]
    bad_symbols = [item for item in symbols if item not in ALLOWED_SYMBOLS]
    if bad_symbols:
        _reject(f"本步只允许 BTCUSDT、ETHUSDT: {', '.join(bad_symbols)}", ["symbols"])

    markets_raw = payload.get("market_types") or []
    if not isinstance(markets_raw, list) or not markets_raw:
        _reject("market_types 必须是非空数组", ["market_types"])
    market_types = [str(item).lower() for item in markets_raw]
    bad_markets = [item for item in market_types if item not in ALLOWED_MARKET_TYPES]
    if bad_markets:
        _reject(f"market_types 只允许 spot、futures: {', '.join(bad_markets)}", ["market_types"])

    timeframe = str(payload.get("timeframe") or "").strip()
    if timeframe not in ALLOWED_TIMEFRAMES:
        _reject("timeframe 不在已有 K 线周期集合内", ["timeframe"])

    tools_raw = payload.get("tools") or []
    if not isinstance(tools_raw, list):
        _reject("tools 必须是数组", ["tools"])
    tools = [str(item) for item in tools_raw]
    bad_tools = [item for item in tools if item not in READ_ONLY_TOOLS]
    if bad_tools:
        _reject(f"tools 只能是只读白名单子集: {', '.join(bad_tools)}", ["tools"])

    if "capital_quota" not in payload or payload.get("capital_quota") is None:
        _reject("capital_quota 必须为正数", ["capital_quota"])
    raw_quota = payload["capital_quota"]
    if isinstance(raw_quota, bool):
        _reject("capital_quota 必须为正数", ["capital_quota"])
    try:
        quota = float(raw_quota)
    except (TypeError, ValueError):
        _reject("capital_quota 必须为正数", ["capital_quota"])
    if not math.isfinite(quota) or quota <= 0:
        _reject("capital_quota 必须为正数", ["capital_quota"])

    return {
        "name": name or "未命名智能体",
        "prompt": prompt,
        "thesis": thesis,
        "symbols": symbols,
        "market_types": market_types,
        "timeframe": timeframe,
        "tools": tools,
        "capital_quota": quota,
        "memory": memory,
    }


def canonical_spec(spec: dict[str, Any]) -> dict[str, Any]:
    return {field: spec.get(field) for field in SPEC_FIELDS}


def spec_hash(spec: dict[str, Any]) -> str:
    blob = json.dumps(canonical_spec(spec), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _change_type(old: Any, new: Any) -> str:
    empty_old = old in (None, "", [], {})
    empty_new = new in (None, "", [], {})
    if old == new:
        return "unchanged"
    if empty_old and not empty_new:
        return "added"
    if not empty_old and empty_new:
        return "removed"
    return "modified"


def compute_diff(base: dict[str, Any] | None, draft: dict[str, Any]) -> list[dict[str, Any]]:
    """服务端按字段比较草稿和基准版本。不信任模型给出的 Diff。"""
    baseline = canonical_spec(base or empty_spec())
    current = canonical_spec(draft)
    rows: list[dict[str, Any]] = []
    for field in SPEC_FIELDS:
        old = baseline.get(field)
        new = current.get(field)
        rows.append({"field": field, "old": old, "new": new, "change": _change_type(old, new)})
    return rows


def snapshot_learnable_params(*, live_version: Any | None) -> dict[str, Any]:
    """有 live 版本时复制其 LEARNABLE_KEYS；仅 current_live 为空时才用 DEFAULT_PARAMS。"""
    if live_version is None:
        return dict(DEFAULT_PARAMS)
    payload = live_version.new_value_json or {}
    raw = payload.get("params") if isinstance(payload.get("params"), dict) else payload
    if not isinstance(raw, dict):
        raw = {}
    return {key: raw[key] for key in LEARNABLE_KEYS if key in raw}
