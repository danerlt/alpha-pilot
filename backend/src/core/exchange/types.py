"""Exchange-agnostic value types used by ExchangeAdapter.

Pydantic models so JSON serialization + validation come for free. These
types are the contract between the business layer and any concrete exchange
implementation; nothing exchange-specific (e.g. Binance symbols, tick sizes)
leaks through.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class Kline(BaseModel):
    symbol: str
    timeframe: str
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


class Ticker(BaseModel):
    symbol: str
    price: float
    fetched_at: datetime | None = None


class Ticker24h(BaseModel):
    """24h 行情统计 (handoff P2 行情页)。"""

    symbol: str
    last_price: float
    price_change_pct: float  # 24h 涨跌幅小数 (-0.05 = -5%)
    high_24h: float
    low_24h: float
    volume_24h: float  # base asset 量
    quote_volume_24h: float  # USDT 量


class FuturesMetrics(BaseModel):
    """USDT-M 公共行情指标 (装饰性数据; 不可用时字段为 None)。"""

    symbol: str
    mark_price: float | None = None
    index_price: float | None = None
    funding_rate: float | None = None
    next_funding_time: datetime | None = None
    open_interest: float | None = None


class OrderRequest(BaseModel):
    symbol: str
    side: Literal["BUY", "SELL"]
    order_type: Literal["MARKET", "LIMIT", "STOP_MARKET", "STOP_LOSS_LIMIT", "TAKE_PROFIT_MARKET"]
    quantity: float
    price: float | None = None  # required for LIMIT / STOP_LOSS_LIMIT
    client_order_id: str | None = None  # trace_id carrier for idempotency
    market_type: Literal["SPOT", "USDM_PERP", "USDM_DELIVERY"] = "SPOT"
    reduce_only: bool = False
    position_side: Literal["LONG", "SHORT"] | None = None
    leverage: float | None = None
    margin_mode: Literal["ISOLATED", "CROSS"] | None = None
    stop_price: float | None = None
    time_in_force: str | None = None
    working_type: str | None = None
    close_position: bool = False


class ExchangeFilters(BaseModel):
    symbol: str
    market_type: str
    status: str = "TRADING"
    step_size: float = 0.00000001
    tick_size: float = 0.00000001
    min_qty: float = 0.0
    min_notional: float = 0.0
    max_leverage: float | None = None


class FuturesWallet(BaseModel):
    wallet_usdt: float = 0.0
    available_usdt: float = 0.0
    margin_used: float = 0.0
    unrealized_pnl: float = 0.0


class FundingIncome(BaseModel):
    symbol: str
    rate: float
    payment_usdt: float
    funding_time: datetime


class ExchangeSpotBalance(BaseModel):
    asset: str
    free: float
    locked: float
    total: float


class ExchangeFuturesPosition(BaseModel):
    symbol: str
    position_side: Literal["LONG", "SHORT"]
    quantity: float
    entry_price: float
    mark_price: float
    unrealized_pnl: float
    leverage: float
    margin_mode: Literal["ISOLATED", "CROSS"]
    isolated_margin: float
    liquidation_price: float


class OrderResult(BaseModel):
    exchange_order_id: str
    symbol: str
    side: Literal["BUY", "SELL"]
    order_type: Literal["MARKET", "LIMIT", "STOP_MARKET", "STOP_LOSS_LIMIT", "TAKE_PROFIT_MARKET"]
    status: Literal["NEW", "FILLED", "PARTIALLY_FILLED", "CANCELED", "REJECTED", "EXPIRED"]
    requested_quantity: float
    filled_quantity: float
    avg_fill_price: float | None = None
    client_order_id: str | None = None
    submitted_at: datetime | None = None
    filled_at: datetime | None = None
    market_type: Literal["SPOT", "USDM_PERP", "USDM_DELIVERY"] = "SPOT"
    stop_price: float | None = None
    reduce_only: bool = False
    close_position: bool = False
    working_type: str | None = None
    position_side: Literal["LONG", "SHORT"] | None = None
    price: float | None = None
