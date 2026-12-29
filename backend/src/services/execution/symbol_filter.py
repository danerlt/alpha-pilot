"""SymbolFilterService — 拉取并缓存 spot/fapi exchangeInfo 过滤器, 下单前校验数量与价格。"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.core.exchange.adapter import ExchangeAdapter
from src.core.exchange.types import ExchangeFilters
from src.models.symbol_config import SymbolConfig

logger = logging.getLogger(__name__)

DELIVERY_ENABLED = False  # 第一阶段先永续, 交割放后


@dataclass
class FilterCheckResult:
    ok: bool
    reason: str
    quantity: float
    price: float | None
    filters: ExchangeFilters | None = None


def _to_decimal(value: float | int | str) -> Decimal:
    return Decimal(str(value))


def floor_to_step(value: float, step: float) -> float:
    if step <= 0:
        return value
    d_val = _to_decimal(value)
    d_step = _to_decimal(step)
    floored = (d_val / d_step).to_integral_value(rounding=ROUND_DOWN) * d_step
    return float(floored)


def is_multiple(value: float, step: float) -> bool:
    if step <= 0:
        return True
    d_val = _to_decimal(value)
    d_step = _to_decimal(step)
    remainder = d_val % d_step
    return remainder == 0 or abs(remainder - d_step) < Decimal("1e-12")


class SymbolFilterService:
    def __init__(self, session: Session, adapter: ExchangeAdapter):
        self._session = session
        self._adapter = adapter

    def find_config(self, symbol: str, market_type: str) -> SymbolConfig | None:
        return self._session.execute(
            select(SymbolConfig).where(
                SymbolConfig.symbol == symbol,
                SymbolConfig.market_type == market_type,
            )
        ).scalars().first()

    def sync_filters(self, symbol: str, market_type: str) -> ExchangeFilters | None:
        filters = self._adapter.get_exchange_filters(symbol, market_type=market_type)
        cfg = self.find_config(symbol, market_type)
        if filters is None:
            if cfg is not None and cfg.step_size is not None:
                return ExchangeFilters(
                    symbol=symbol, market_type=market_type, status=cfg.status or "TRADING",
                    step_size=float(cfg.step_size or 0.00000001),
                    tick_size=float(cfg.tick_size or 0.00000001),
                    min_qty=float(cfg.min_qty or 0),
                    min_notional=float(cfg.min_notional or 0),
                    max_leverage=float(cfg.max_leverage_override) if cfg.max_leverage_override else None,
                )
            return None
        if cfg is not None:
            cfg.step_size = filters.step_size
            cfg.tick_size = filters.tick_size
            cfg.min_qty = filters.min_qty
            cfg.min_notional = filters.min_notional
            cfg.status = filters.status if filters.status else cfg.status
            cfg.filters_synced_at = datetime.now(timezone.utc)
            self._session.flush()
        return filters

    def validate(
        self,
        *,
        symbol: str,
        market_type: str,
        quantity: float,
        price: float | None,
        adjust: bool = False,
        required: bool = True,
    ) -> FilterCheckResult:
        filters = self.sync_filters(symbol, market_type)
        if filters is None:
            if required:
                return FilterCheckResult(False, "无法获取交易规则, 拒绝开仓", quantity, price, None)
            return FilterCheckResult(True, "filters_unavailable_close_allowed", quantity, price, None)

        qty = quantity
        px = price
        if adjust:
            qty = floor_to_step(qty, filters.step_size)
            if px is not None:
                px = floor_to_step(px, filters.tick_size)

        if qty < filters.min_qty:
            return FilterCheckResult(False, f"数量 {qty} 小于最小数量 {filters.min_qty}", qty, px, filters)
        if not is_multiple(qty, filters.step_size):
            return FilterCheckResult(False, f"数量 {qty} 不符合步长 {filters.step_size}", qty, px, filters)
        if px is not None and not is_multiple(px, filters.tick_size):
            return FilterCheckResult(False, f"价格 {px} 不符合价格步长 {filters.tick_size}", qty, px, filters)
        notional_price = px if px is not None else None
        if notional_price is None:
            try:
                notional_price = float(self._adapter.get_ticker(symbol, market_type=market_type).price)
            except TypeError:
                notional_price = float(self._adapter.get_ticker(symbol).price)
        notional = qty * float(notional_price)
        if filters.min_notional > 0 and notional + 1e-12 < filters.min_notional:
            return FilterCheckResult(False, f"名义金额 {notional:.8f} 低于最小值 {filters.min_notional}", qty, px, filters)
        return FilterCheckResult(True, "ok", qty, px, filters)
