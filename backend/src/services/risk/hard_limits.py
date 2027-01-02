"""硬风控阈值读写 — GET 只读生效值; POST 必须确认并写前后值审计。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from src.common.exception.errors import BusinessRuleException
from src.common.response.response_code import ErrorCode
from src.configs.app_configs import get_settings
from src.cruds.account_entity_crud import risk_profile_crud
from src.models.audit_log import AuditLog
from src.services.system.runtime_config import (
    MAX_CONSECUTIVE_LOSSES,
    MAX_DAILY_LOSS_PCT,
    MAX_POSITION_SIZE_PCT,
    MAX_SINGLE_RISK_PCT,
    apply_runtime_settings_refresh,
    build_fernet,
    upsert_system_setting,
)

HARD_LIMIT_KEYS = {
    "max_daily_loss_pct",
    "max_position_size_pct",
    "max_consecutive_losses",
    "max_single_risk_pct",
    "max_leverage_crypto",
    "max_leverage_stock_token",
    "margin_mode_default",
    "max_futures_margin_pct",
    "max_futures_gross_exposure_pct",
    "funding_rate_open_block",
    "default_leverage_crypto",
    "default_leverage_stock_token",
    "max_futures_isolated_unrealized_loss_pct",
    "max_spot_unrealized_loss_pct",
    "max_total_unrealized_loss_pct",
    "max_total_equity_drawdown_pct",
}

UPNL_BOUNDS = {
    "max_futures_isolated_unrealized_loss_pct": (0.05, 0.50),
    "max_spot_unrealized_loss_pct": (0.02, 0.15),
    "max_total_unrealized_loss_pct": (0.005, 0.05),
    "max_total_equity_drawdown_pct": (0.01, 0.10),
}

RUNTIME_BLOCKED_HARD_KEYS = {
    "max_position_size_pct",
    "max_daily_loss_pct",
    "max_consecutive_losses",
    "max_single_risk_pct",
}


def read_limits(session: Session) -> dict:
    settings = get_settings()
    profile = risk_profile_crud.find_active(session)
    return {
        "max_position_size_pct": float(settings.MAX_POSITION_SIZE_PCT),
        "max_daily_loss_pct": float(settings.MAX_DAILY_LOSS_PCT),
        "max_consecutive_losses": int(settings.MAX_CONSECUTIVE_LOSSES),
        "max_single_risk_pct": float(settings.MAX_SINGLE_RISK_PCT),
        "min_rr_ratio": float(profile.min_rr_ratio) if profile else None,
        "sl_atr_min_mult": float(profile.sl_atr_min_mult) if profile else None,
        "sl_atr_max_mult": float(profile.sl_atr_max_mult) if profile else None,
        "max_leverage_crypto": float(profile.max_leverage_crypto) if profile else 5.0,
        "max_leverage_stock_token": float(profile.max_leverage_stock_token) if profile else 3.0,
        "default_leverage_crypto": float(profile.default_leverage_crypto) if profile else 3.0,
        "default_leverage_stock_token": float(profile.default_leverage_stock_token) if profile else 2.0,
        "margin_mode_default": profile.margin_mode_default if profile else "ISOLATED",
        "max_futures_margin_pct": float(profile.max_futures_margin_pct) if profile else 0.15,
        "max_futures_gross_exposure_pct": float(profile.max_futures_gross_exposure_pct) if profile else 0.5,
        "funding_rate_open_block": float(profile.funding_rate_open_block) if profile else 0.001,
        "max_futures_isolated_unrealized_loss_pct": float(profile.max_futures_isolated_unrealized_loss_pct) if profile else 0.30,
        "max_spot_unrealized_loss_pct": float(profile.max_spot_unrealized_loss_pct) if profile else 0.08,
        "max_total_unrealized_loss_pct": float(profile.max_total_unrealized_loss_pct) if profile else 0.03,
        "max_total_equity_drawdown_pct": float(profile.max_total_equity_drawdown_pct) if profile else 0.05,
    }


def update_limits(
    session: Session,
    *,
    confirmation: str | None,
    changes: dict,
    reason: str | None,
    operator_user_id: int,
    source: str = "human",
) -> dict:
    if source == "ai":
        raise BusinessRuleException("AI 不能修改硬风控阈值", ErrorCode.FORBIDDEN)
    if confirmation != "UPDATE RISK LIMITS":
        raise BusinessRuleException("硬风控修改缺少确认", ErrorCode.HARD_LIMIT_CONFIRM_REQUIRED)
    if not changes:
        raise BusinessRuleException("changes 不能为空", ErrorCode.PARAM_ERROR)

    unknown = set(changes) - HARD_LIMIT_KEYS
    if unknown:
        raise BusinessRuleException(f"不支持的硬风控键: {sorted(unknown)}", ErrorCode.PARAM_ERROR)

    from src.common.numeric import validate_finite_number

    for key, value in changes.items():
        if key == "margin_mode_default":
            continue
        integer_only = key == "max_consecutive_losses"
        num = validate_finite_number(value, field=key, integer_only=integer_only)
        if key in UPNL_BOUNDS:
            lo, hi = UPNL_BOUNDS[key]
            if num < lo:
                raise BusinessRuleException(f"{key} 低于下限", ErrorCode.VALIDATION_ERROR)
            if num > hi:
                raise BusinessRuleException(f"{key} 超过硬红线", ErrorCode.RISK_REJECTED)

    before = read_limits(session)
    profile = risk_profile_crud.find_active(session)
    profile_keys = {
        "max_leverage_crypto", "max_leverage_stock_token", "margin_mode_default",
        "max_futures_margin_pct", "max_futures_gross_exposure_pct", "funding_rate_open_block",
        "default_leverage_crypto", "default_leverage_stock_token",
        *UPNL_BOUNDS.keys(),
    }
    if profile is None and (set(changes) & profile_keys):
        from src.common.exception.errors import ServiceException
        raise ServiceException("未找到激活的风控配置模板", ErrorCode.NOT_FOUND)
    from src.configs.app_configs import get_app_config as get_base_settings

    fernet = build_fernet(get_base_settings().APP_CONFIG_MASTER_KEY)
    runtime_map = {
        "max_position_size_pct": MAX_POSITION_SIZE_PCT,
        "max_daily_loss_pct": MAX_DAILY_LOSS_PCT,
        "max_consecutive_losses": MAX_CONSECUTIVE_LOSSES,
        "max_single_risk_pct": MAX_SINGLE_RISK_PCT,
    }
    for key, value in changes.items():
        if key in runtime_map:
            upsert_system_setting(session, key=runtime_map[key], value=value, fernet=fernet, description=key)
        if profile is not None and hasattr(profile, key):
            setattr(profile, key, value)
    session.flush()
    apply_runtime_settings_refresh(
        session,
        master_key=get_base_settings().APP_CONFIG_MASTER_KEY,
        default_trading_mode=get_base_settings().TRADING_MODE,
    )
    after = read_limits(session)
    session.add(AuditLog(
        account_id=1, user_id=operator_user_id,
        action="update_hard_limits", resource_type="risk_limits", resource_id="hard_limits",
        before_json={k: before.get(k) for k in changes},
        after_json={k: after.get(k) for k in changes} | {"reason": reason, "operator_user_id": operator_user_id},
    ))
    session.flush()
    return after
