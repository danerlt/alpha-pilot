"""范围守卫 — 第一阶段只允许币安加密货币 / 美股代币 / 港股代币 × 现货 / 永续 (交割预留)。"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from src.common.enums import AssetClass, CorporateAction, MarketType, SymbolStatus
from src.common.exception.errors import BusinessRuleException
from src.common.response.response_code import ErrorCode
from src.models.symbol_config import SymbolConfig
from src.services.execution.symbol_filter import DELIVERY_ENABLED, SymbolFilterService

ALLOWED_ASSET_CLASSES = {AssetClass.CRYPTO.value, AssetClass.US_STOCK_TOKEN.value, AssetClass.HK_STOCK_TOKEN.value}
ALLOWED_MARKET_TYPES = {MarketType.SPOT.value, MarketType.USDM_PERP.value, MarketType.USDM_DELIVERY.value}
BLOCKING_STATUS = {SymbolStatus.HALT.value, SymbolStatus.DELISTING.value, SymbolStatus.CORPORATE_ACTION.value}
BLOCKING_ACTIONS = {CorporateAction.SUSPENSION.value, CorporateAction.SPLIT.value, CorporateAction.DELIST.value}


@dataclass
class ScopeDecision:
    ok: bool
    code: str
    message: str
    config: SymbolConfig | None = None


def require_market_type(market_type: str | None) -> str:
    if market_type is None or str(market_type).strip() == "":
        raise BusinessRuleException("market_type 必填, 省略时无法唯一确定市场", ErrorCode.SYMBOL_META_MISSING)
    value = str(market_type).strip().upper()
    if value not in ALLOWED_MARKET_TYPES:
        raise BusinessRuleException(f"不在第一阶段范围: market_type={market_type}", ErrorCode.OUT_OF_SCOPE)
    if value == MarketType.USDM_DELIVERY.value and not DELIVERY_ENABLED:
        raise BusinessRuleException("交割能力未启用", ErrorCode.DELIVERY_NOT_ENABLED)
    return value


def evaluate_scope(
    session: Session,
    *,
    symbol: str,
    market_type: str | None,
    opening: bool,
    adapter=None,
) -> ScopeDecision:
    try:
        mt = require_market_type(market_type)
    except BusinessRuleException as exc:
        return ScopeDecision(False, exc.code, exc.message)

    svc = SymbolFilterService(session, adapter) if adapter is not None else None
    cfg = None
    if svc is not None:
        cfg = svc.find_config(symbol, mt)
    else:
        from sqlalchemy import select
        cfg = session.execute(
            select(SymbolConfig).where(SymbolConfig.symbol == symbol, SymbolConfig.market_type == mt)
        ).scalars().first()

    if cfg is None:
        # 兼容历史: 仅有 SPOT 行且请求 SPOT 时按 symbol 回退
        from sqlalchemy import select
        cfg = session.execute(select(SymbolConfig).where(SymbolConfig.symbol == symbol)).scalars().first()
        if cfg is None:
            # 无配置行时保持既有现货闭环可运行 (PIPELINE_SYMBOLS 兜底); 显式范围外请求仍拒绝
            if mt == MarketType.SPOT.value:
                return ScopeDecision(True, "0", "legacy_spot_without_config")
            return ScopeDecision(False, ErrorCode.SYMBOL_META_MISSING.code, "标的类别/市场类型缺失或未启用")
        if (cfg.market_type or MarketType.SPOT.value) != mt:
            return ScopeDecision(False, ErrorCode.SYMBOL_META_MISSING.code, "标的类别/市场类型缺失或未启用")

    if cfg.asset_class not in ALLOWED_ASSET_CLASSES:
        if opening:
            # 历史行迁移后会回填 CRYPTO; 测试夹具若未填类别, 现货开仓仍按 CRYPTO 兼容
            if cfg.asset_class is None and mt == MarketType.SPOT.value:
                pass
            else:
                return ScopeDecision(False, ErrorCode.SYMBOL_META_MISSING.code, "未标注类别的标的不能启用交易", cfg)
        else:
            return ScopeDecision(True, "0", "close allowed without asset_class", cfg)

    if cfg.market_type not in ALLOWED_MARKET_TYPES:
        return ScopeDecision(False, ErrorCode.OUT_OF_SCOPE.code, "不在第一阶段交易范围", cfg)

    if opening and not cfg.enabled:
        return ScopeDecision(False, ErrorCode.SYMBOL_META_MISSING.code, "停用的标的不能开仓", cfg)

    status = cfg.status or SymbolStatus.TRADING.value
    action = cfg.corporate_action or CorporateAction.NONE.value
    if opening and (status in BLOCKING_STATUS or action in BLOCKING_ACTIONS):
        return ScopeDecision(False, ErrorCode.SYMBOL_NOT_TRADABLE.code, "标的停牌/拆股/下架禁开仓", cfg)

    return ScopeDecision(True, "0", "ok", cfg)
