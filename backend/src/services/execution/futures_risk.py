"""合约杠杆 / 保证金 / 强平价 / 资金费开仓限制。硬规则, 不可被 override 绕过。"""
from __future__ import annotations

from src.common.enums import AssetClass, MarginMode, MarketType
from src.models.account_entity import RiskProfile

MAINT_MARGIN_RATE = 0.004  # 预估维持保证金率, 用于强平价近似


def system_leverage_cap(profile: RiskProfile, asset_class: str | None) -> float:
    if asset_class in {AssetClass.US_STOCK_TOKEN.value, AssetClass.HK_STOCK_TOKEN.value}:
        return float(profile.max_leverage_stock_token or 3)
    return float(profile.max_leverage_crypto or 5)


def default_leverage(profile: RiskProfile, asset_class: str | None) -> float:
    if asset_class in {AssetClass.US_STOCK_TOKEN.value, AssetClass.HK_STOCK_TOKEN.value}:
        return float(profile.default_leverage_stock_token or 2)
    return float(profile.default_leverage_crypto or 3)


def effective_max_leverage(
    *,
    profile: RiskProfile,
    asset_class: str | None,
    exchange_cap: float | None,
    symbol_override: float | None,
) -> float:
    cap = system_leverage_cap(profile, asset_class)
    if exchange_cap is not None and exchange_cap > 0:
        cap = min(cap, float(exchange_cap))
    if symbol_override is not None and symbol_override > 0:
        cap = min(cap, float(symbol_override))
    return cap


def estimate_liquidation_price(*, entry: float, leverage: float, side: str) -> float:
    lev = max(float(leverage), 1.0)
    if side == "SHORT":
        return entry * (1.0 + 1.0 / lev - MAINT_MARGIN_RATE)
    return entry * (1.0 - 1.0 / lev + MAINT_MARGIN_RATE)


def stop_loss_before_liquidation(*, side: str, stop_loss: float, liquidation_price: float, mark_price: float | None = None) -> bool:
    """开仓与挂止损统一 0.5% 强平价缓冲。"""
    if liquidation_price is None:
        return False
    if side == "SHORT":
        upper = liquidation_price * 0.995
        if mark_price is not None:
            return mark_price < stop_loss < upper
        return stop_loss < upper
    lower = liquidation_price * 1.005
    if mark_price is not None:
        return lower < stop_loss < mark_price
    return stop_loss > lower


def is_futures(market_type: str | None) -> bool:
    return market_type in {MarketType.USDM_PERP.value, MarketType.USDM_DELIVERY.value}


def funding_blocks_open(rate: float | None, threshold: float) -> bool:
    if rate is None:
        return False
    return abs(float(rate)) >= float(threshold)


def resolve_margin_mode(requested: str | None, profile: RiskProfile) -> str:
    mode = (requested or profile.margin_mode_default or MarginMode.ISOLATED.value).upper()
    return mode
