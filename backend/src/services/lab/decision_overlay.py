"""Select live/canary params for a decision and apply whitelist overlays."""
from __future__ import annotations

from sqlalchemy.orm import Session

from src.services.insight.regime.classifier import RegimeClassifier
from src.services.lab.evolution_config import get_thresholds
from src.services.lab.parameter_version_service import ParameterVersionService
from src.services.lab.whitelist import DEFAULT_PARAMS, merge_params
from src.services.strategy.proposal import DecisionProposal


def in_canary_scope(symbol: str, scope: dict | None) -> bool:
    symbols = (scope or {}).get("symbols") or []
    return symbol in symbols


def resolve_overlay(session: Session, *, trading_mode: str, symbol: str) -> dict:
    versions = ParameterVersionService(session)
    live = versions.current_live(trading_mode)
    canary = versions.current_canary(trading_mode)
    thresholds = get_thresholds(session, trading_mode)
    live_params = versions.live_params(trading_mode)
    degrade = versions.current_ids(trading_mode)[0] is None
    if degrade:
        live_params = dict(DEFAULT_PARAMS)
        state_mult = _degrade_mult(session, trading_mode)
        live_params["size_scale"] = float(live_params.get("size_scale") or 1.0) * state_mult

    use_canary = canary is not None and in_canary_scope(symbol, canary.canary_scope_json)
    if use_canary:
        params = merge_params(live_params, (canary.new_value_json or {}).get("params") or {})
        cap = float(thresholds["canary_size_scale_cap"])
        params["size_scale"] = min(float(params.get("size_scale") or 1.0), cap)
        params["in_canary_scope"] = True
        params["canary_size_scale_cap"] = cap
        return {
            "slot": "canary",
            "version_id": canary.id,
            "params": params,
            "in_canary_scope": True,
        }
    return {
        "slot": "live" if live is not None else "default",
        "version_id": live.id if live is not None else None,
        "params": live_params,
        "in_canary_scope": False,
    }


def _degrade_mult(session: Session, trading_mode: str) -> float:
    from src.services.lab.evolution_config import get_state_row

    row = get_state_row(session, trading_mode, "degrade_size_scale_mult")
    if row is None or row.value_json in (None, ""):
        return 1.0
    return float(row.value_json)


def apply_indicator_overrides(indicators: dict, params: dict) -> dict:
    out = dict(indicators)
    overrides = params.get("indicator_params") or {}
    if not isinstance(overrides, dict):
        return out
    for key, value in overrides.items():
        if key in out and value is not None:
            out[key] = float(value)
    return out


def classify_regime_with_overlay(factors: dict, params: dict):
    thresholds = params.get("regime_thresholds") if isinstance(params.get("regime_thresholds"), dict) else None
    return RegimeClassifier(thresholds=thresholds).classify(factors)


def apply_params_to_proposal(proposal: DecisionProposal, params: dict) -> DecisionProposal:
    data = proposal.model_dump()
    entry = data.get("entry_price")
    sl = data.get("stop_loss")
    tp = data.get("take_profit")
    action = data.get("action")
    sl_mult = params.get("sl_mult")
    tp_mult = params.get("tp_mult")
    size_scale = params.get("size_scale")

    if entry and sl and sl_mult:
        if action == "OPEN_SHORT":
            data["stop_loss"] = round(entry + (sl - entry) * float(sl_mult), 8)
        else:
            data["stop_loss"] = round(entry - (entry - sl) * float(sl_mult), 8)
    if entry and tp and tp_mult:
        if action == "OPEN_SHORT":
            data["take_profit"] = round(entry - (entry - tp) * float(tp_mult), 8)
        else:
            data["take_profit"] = round(entry + (tp - entry) * float(tp_mult), 8)
    effective_scale = float(size_scale) if size_scale else 1.0
    weights = params.get("strategy_weights") or {}
    mode = data.get("strategy_mode")
    if isinstance(weights, dict) and mode in weights:
        effective_scale *= float(weights[mode])
    if params.get("in_canary_scope"):
        cap = float(params.get("canary_size_scale_cap") or 0.2)
        effective_scale = min(effective_scale, cap)
    if data.get("position_size_pct"):
        data["position_size_pct"] = min(round(float(data["position_size_pct"]) * effective_scale, 6), 1.0)

    if action in {"OPEN_LONG", "OPEN_SHORT"}:
        new_sl = data.get("stop_loss")
        if not new_sl or not entry or float(new_sl) == float(entry):
            data["action"] = "HOLD"
            data["risk_note"] = ((data.get("risk_note") or "") + " | overlay_stop_loss_required").strip(" |")
        elif action == "OPEN_LONG" and float(new_sl) >= float(entry):
            data["action"] = "HOLD"
            data["risk_note"] = ((data.get("risk_note") or "") + " | overlay_invalid_long_stop").strip(" |")
        elif action == "OPEN_SHORT" and float(new_sl) <= float(entry):
            data["action"] = "HOLD"
            data["risk_note"] = ((data.get("risk_note") or "") + " | overlay_invalid_short_stop").strip(" |")
        if data.get("market_type") == "SPOT" and data.get("action") == "OPEN_SHORT":
            data["action"] = "HOLD"
            data["risk_note"] = ((data.get("risk_note") or "") + " | overlay_spot_short_forbidden").strip(" |")
    return DecisionProposal.model_validate(data)
