"""Market — /api/market (handoff P2 §3.1 行情域)。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.response.response_schema import Response
from src.configs.app_configs import get_settings
from src.controllers.dependencies import get_adapter, get_current_user
from src.db.session import get_db
from src.schemas.market_read import KlineRead, MarketSymbolRead, TickerOut
from src.services.execution.market_query import MarketQueryService

router = APIRouter(prefix="/api/market", tags=["market"])


def _trading_mode() -> str:
    settings = get_settings()
    mode = settings.TRADING_MODE
    return mode.value if hasattr(mode, "value") else mode


@router.get("/klines", response_model=Response[list[KlineRead]])
@api_response()
def get_klines(
    symbol: str = Query(min_length=1, max_length=20),
    interval: str = Query(default="1h", max_length=10),
    limit: int = Query(default=200, ge=1, le=1000),
    market_type: str | None = Query(default=None, description="SPOT / USDM_PERP / USDM_DELIVERY; 省略时按 SPOT 兼容"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    adapter=Depends(get_adapter),
):
    """K线查询 (要求登录): DB 新鲜够量走库, 否则交易所直取。可按 market_type 区分现货与永续。"""
    return MarketQueryService(db, adapter).get_klines(
        trading_mode=_trading_mode(), symbol=symbol, interval=interval, limit=limit, market_type=market_type,
    )


@router.get("/ticker", response_model=Response[TickerOut])
@api_response()
def get_ticker(
    symbol: str = Query(min_length=1, max_length=20),
    market_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    adapter=Depends(get_adapter),
):
    """24h 行情统计 + 标记价/资金费率/OI (要求登录; 合约指标不可用时为 null)。"""
    return MarketQueryService(db, adapter).get_ticker(symbol=symbol, market_type=market_type)


@router.get("/symbols", response_model=Response[list[MarketSymbolRead]])
@api_response()
def list_symbols(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    adapter=Depends(get_adapter),
):
    """自选列表: 启用交易对的价格/涨跌/量 + 是否持仓 + 当前 regime (要求登录)。"""
    return MarketQueryService(db, adapter).list_symbols(trading_mode=_trading_mode())
