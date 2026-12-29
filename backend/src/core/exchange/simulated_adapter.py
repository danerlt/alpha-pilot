"""模拟交易所 — 测试与无 testnet 的代币标的验收使用, 不访问主网、不使用真实密钥。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from src.core.exchange.adapter import ExchangeAdapter
from src.core.exchange.types import (
    ExchangeFilters,
    FundingIncome,
    FuturesMetrics,
    FuturesWallet,
    Kline,
    OrderRequest,
    OrderResult,
    Ticker,
    Ticker24h,
)


class SimulatedAdapter(ExchangeAdapter):
    def __init__(
        self,
        *,
        trading_mode: Literal["testnet", "mainnet"] = "testnet",
        prices: dict[str, float] | None = None,
        fill_mode: str = "FILLED",
        filters: dict[tuple[str, str], ExchangeFilters] | None = None,
        funding_rate: float = 0.0001,
        futures_wallet: float = 10_000.0,
        spot_balance: float = 10_000.0,
        leverage_cap: float | None = 20.0,
        tradable: dict[tuple[str, str], bool] | None = None,
        filters_unavailable: bool = False,
        funding_unavailable: bool = False,
        fail_set_margin: bool = False,
        fail_set_leverage: bool = False,
        funding_income: list | None = None,
    ):
        self._trading_mode = trading_mode
        self.prices = prices or {"BTCUSDT": 50_000.0, "ETHUSDT": 3_000.0}
        self.fill_mode = fill_mode  # FILLED | NEW | PARTIALLY_FILLED
        self.filters = filters or {}
        self.funding_rate = funding_rate
        self._futures_wallet = futures_wallet
        self._spot_balance = spot_balance
        self.leverage_cap = leverage_cap
        self.tradable = tradable or {}
        self.orders: dict[str, OrderResult] = {}
        self.leverage_set: dict[str, int] = {}
        self.margin_mode_set: dict[str, str] = {}
        self.cancelled: list[str] = []
        self.submit_calls: list[OrderRequest] = []
        self.fail_next_submit = False
        self.fail_close_symbols: set[str] = set()
        self.filters_unavailable = filters_unavailable
        self.funding_unavailable = funding_unavailable
        self.fail_set_margin = fail_set_margin
        self.fail_set_leverage = fail_set_leverage
        self._funding_income = funding_income or []

    @property
    def trading_mode(self) -> Literal["testnet", "mainnet"]:
        return self._trading_mode

    def _price(self, symbol: str) -> float:
        return float(self.prices.get(symbol, 100.0))

    def get_ticker(self, symbol: str, *, market_type: str = "SPOT") -> Ticker:
        return Ticker(symbol=symbol, price=self._price(symbol), fetched_at=datetime.now(timezone.utc))

    def get_klines(self, symbol: str, timeframe: str, *, limit: int = 300, end_time: int | None = None, market_type: str = "SPOT") -> list[Kline]:
        now = datetime.now(timezone.utc)
        px = self._price(symbol)
        return [Kline(symbol=symbol, timeframe=timeframe, open_time=now, open=px, high=px, low=px, close=px, volume=1.0)]

    def get_ticker_24h(self, symbol: str, *, market_type: str = "SPOT") -> Ticker24h | None:
        px = self._price(symbol)
        return Ticker24h(symbol=symbol, last_price=px, price_change_pct=0.0, high_24h=px, low_24h=px, volume_24h=1.0, quote_volume_24h=px)

    def get_futures_metrics(self, symbol: str) -> FuturesMetrics | None:
        if self.funding_unavailable:
            return None
        px = self._price(symbol)
        return FuturesMetrics(symbol=symbol, mark_price=px, index_price=px, funding_rate=self.funding_rate, next_funding_time=datetime.now(timezone.utc), open_interest=1000.0)

    def submit_order(self, request: OrderRequest) -> OrderResult:
        self.submit_calls.append(request)
        if self.fail_next_submit:
            self.fail_next_submit = False
            from src.core.exchange.retry import PermanentExchangeError
            raise PermanentExchangeError("simulated submit failure")
        if request.reduce_only and request.symbol in self.fail_close_symbols:
            from src.core.exchange.retry import PermanentExchangeError
            raise PermanentExchangeError("simulated close failure")
        key = (request.symbol, request.market_type)
        if self.tradable.get(key) is False:
            from src.core.exchange.retry import PermanentExchangeError
            raise PermanentExchangeError("symbol not tradable")

        status = self.fill_mode
        if request.order_type == "LIMIT" and self.fill_mode == "FILLED":
            # 限价默认挂单, 除非测试显式要求立即成交以外的模式
            status = "NEW"
        filled = 0.0
        avg = None
        if status == "FILLED":
            filled = request.quantity
            avg = request.price or self._price(request.symbol)
        elif status == "PARTIALLY_FILLED":
            filled = request.quantity / 2
            avg = request.price or self._price(request.symbol)
        oid = uuid4().hex[:12]
        result = OrderResult(
            exchange_order_id=oid, symbol=request.symbol, side=request.side,
            order_type=request.order_type, status=status,  # type: ignore[arg-type]
            requested_quantity=request.quantity, filled_quantity=filled,
            avg_fill_price=avg, client_order_id=request.client_order_id,
        )
        self.orders[oid] = result
        return result

    def fill_order(self, exchange_order_id: str, *, quantity: float | None = None) -> OrderResult:
        order = self.orders[exchange_order_id]
        qty = quantity if quantity is not None else order.requested_quantity
        updated = order.model_copy(update={
            "status": "FILLED" if qty >= order.requested_quantity - 1e-12 else "PARTIALLY_FILLED",
            "filled_quantity": qty,
            "avg_fill_price": self._price(order.symbol),
        })
        self.orders[exchange_order_id] = updated
        return updated

    def get_order(self, symbol: str, exchange_order_id: str, *, market_type: str = "SPOT") -> OrderResult:
        return self.orders[exchange_order_id]

    def cancel_order(self, symbol: str, exchange_order_id: str, *, market_type: str = "SPOT") -> OrderResult:
        order = self.orders[exchange_order_id]
        if order.status == "FILLED":
            return order
        updated = order.model_copy(update={"status": "CANCELED"})
        self.orders[exchange_order_id] = updated
        self.cancelled.append(exchange_order_id)
        return updated

    def get_balance(self, asset: str) -> float:
        return self._spot_balance if asset == "USDT" else 0.0

    def get_exchange_filters(self, symbol: str, *, market_type: str = "SPOT") -> ExchangeFilters | None:
        if self.filters_unavailable:
            return None
        cached = self.filters.get((symbol, market_type))
        if cached is not None:
            return cached
        return ExchangeFilters(
            symbol=symbol, market_type=market_type, status="TRADING",
            step_size=0.00001, tick_size=0.01, min_qty=0.00001, min_notional=5.0,
            max_leverage=self.leverage_cap if market_type != "SPOT" else None,
        )

    def get_futures_wallet(self) -> FuturesWallet | None:
        return FuturesWallet(wallet_usdt=self._futures_wallet, available_usdt=self._futures_wallet, margin_used=0.0, unrealized_pnl=0.0)

    def set_leverage(self, symbol: str, leverage: int) -> None:
        if self.fail_set_leverage:
            raise RuntimeError("simulated set_leverage failure")
        self.leverage_set[symbol] = leverage

    def set_margin_mode(self, symbol: str, margin_mode: str) -> None:
        if self.fail_set_margin:
            raise RuntimeError("simulated set_margin_mode failure")
        self.margin_mode_set[symbol] = margin_mode

    def get_leverage_bracket_cap(self, symbol: str) -> float | None:
        return self.leverage_cap

    def get_funding_income(self, symbol: str | None = None) -> list[FundingIncome]:
        return list(self._funding_income)

    def list_open_orders(self, *, market_type: str = "SPOT") -> list[OrderResult]:
        return [o for o in self.orders.values() if o.status in {"NEW", "PARTIALLY_FILLED"}]
