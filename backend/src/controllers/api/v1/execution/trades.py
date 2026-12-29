"""Trades — /api/trades."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.response.response_schema import Response
from src.configs.app_configs import get_settings
from src.controllers.dependencies import get_current_user
from src.db.session import get_db
from src.models.trade import Trade
from src.schemas.execution_read import TradeRead

router = APIRouter(prefix="/api/trades", tags=["trades"])


@router.get("", response_model=Response[list[TradeRead]])
@api_response()
def list_trades(
    # post-Plan5 安全审计 M3: limit 加上限防 DoS / OOM
    limit: int = Query(default=50, ge=1, le=500),
    market_type: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """返回最近 N 条已完成交易记录 (要求登录)。"""
    from src.common.enums import MarketType
    from src.common.exception.errors import BusinessRuleException
    from src.common.response.response_code import ErrorCode

    if market_type is not None and market_type not in {m.value for m in MarketType}:
        raise BusinessRuleException("非法 market_type", ErrorCode.VALIDATION_ERROR)

    settings = get_settings()
    q = db.query(Trade).filter(Trade.trading_mode == settings.TRADING_MODE.value)
    if market_type:
        q = q.filter(Trade.market_type == market_type)
    if symbol:
        q = q.filter(Trade.symbol == symbol)
    rows = q.order_by(Trade.closed_at.desc()).limit(limit).all()
    return [
        {
            "id": t.id, "symbol": t.symbol,
            "quantity": float(t.quantity),
            "entry_price": float(t.entry_price),
            "exit_price": float(t.exit_price),
            "pnl": float(t.pnl), "pnl_pct": float(t.pnl_pct),
            "exit_reason": t.exit_reason,
            "strategy_mode": t.strategy_mode,
            "regime": t.regime,
            "opened_at": t.opened_at.isoformat(),
            "closed_at": t.closed_at.isoformat(),
            "holding_seconds": t.holding_seconds,
            "market_type": t.market_type or "SPOT",
            "asset_class": t.asset_class,
            "position_side": t.position_side or t.side or "LONG",
            "leverage": float(t.leverage) if t.leverage is not None else None,
            "funding_pnl": float(t.funding_pnl) if t.funding_pnl is not None else None,
        }
        for t in rows
    ]
