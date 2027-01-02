"""模拟交易所 — 测试与无 testnet 的代币标的验收使用, 不访问主网、不使用真实密钥。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from src.core.exchange.adapter import ExchangeAdapter
from src.core.exchange.retry import PermanentExchangeError
from src.core.exchange.types import (
    ExchangeFilters,
    ExchangeFuturesPosition,
    ExchangeSpotBalance,
    FundingIncome,
    FuturesMetrics,
    FuturesWallet,
    Kline,
    OrderRequest,
    OrderResult,
    Ticker,
    Ticker24h,
)

_STOP_TYPES = {"STOP_MARKET", "STOP_LOSS_LIMIT", "TAKE_PROFIT_MARKET"}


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
        self.spot_balances: dict[str, ExchangeSpotBalance] = {
            "USDT": ExchangeSpotBalance(asset="USDT", free=spot_balance, locked=0.0, total=spot_balance),
            "BTC": ExchangeSpotBalance(asset="BTC", free=0.0, locked=0.0, total=0.0),
            "ETH": ExchangeSpotBalance(asset="ETH", free=0.0, locked=0.0, total=0.0),
        }
        self.futures_positions: list[ExchangeFuturesPosition] = []
        self.permissions = {"read": True, "trade": True, "withdraw": False, "futures": True}
        self.fail_list_open_orders = False
        self.fail_spot_balances = False
        self.fail_futures_positions = False
        self.unsupported_stop_loss_limit = False
        self.hedge_mode = False
        self._client_index: dict[str, str] = {}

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

    def submit_order(self, request: OrderRequest, *, retry_on_transient: bool = True) -> OrderResult:
        self.submit_calls.append(request)
        if self.fail_next_submit:
            self.fail_next_submit = False
            raise PermanentExchangeError("simulated submit failure")
        if request.symbol in self.fail_close_symbols and (request.reduce_only or request.side == "SELL"):
            raise PermanentExchangeError("simulated close failure")
        key = (request.symbol, request.market_type)
        if self.tradable.get(key) is False:
            raise PermanentExchangeError("symbol not tradable")
        if request.order_type == "STOP_LOSS_LIMIT" and self.unsupported_stop_loss_limit:
            raise PermanentExchangeError("STOP_LOSS_LIMIT order type is not supported")

        status = self.fill_mode
        if request.order_type in {"LIMIT", *_STOP_TYPES} and self.fill_mode == "FILLED":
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
            market_type=request.market_type, stop_price=request.stop_price,
            reduce_only=request.reduce_only, close_position=request.close_position,
            working_type=request.working_type, position_side=request.position_side,
            price=request.price,
        )
        self.orders[oid] = result
        if request.client_order_id:
            self._client_index[request.client_order_id] = oid
        if request.market_type == "SPOT" and request.order_type == "STOP_LOSS_LIMIT" and request.side == "SELL":
            self._lock_spot(request.symbol, request.quantity)
        if status == "FILLED":
            self._apply_fill_balances(request, filled)
        return result

    def _base_asset(self, symbol: str) -> str:
        return symbol.replace("USDT", "")

    def _lock_spot(self, symbol: str, qty: float) -> None:
        asset = self._base_asset(symbol)
        bal = self.spot_balances.get(asset) or ExchangeSpotBalance(asset=asset, free=0.0, locked=0.0, total=0.0)
        free = max(0.0, bal.free - qty)
        locked = bal.locked + qty
        self.spot_balances[asset] = ExchangeSpotBalance(asset=asset, free=free, locked=locked, total=free + locked)

    def _unlock_spot(self, symbol: str, qty: float) -> None:
        asset = self._base_asset(symbol)
        bal = self.spot_balances.get(asset) or ExchangeSpotBalance(asset=asset, free=0.0, locked=0.0, total=0.0)
        locked = max(0.0, bal.locked - qty)
        free = bal.free + min(qty, bal.locked)
        self.spot_balances[asset] = ExchangeSpotBalance(asset=asset, free=free, locked=locked, total=free + locked)

    def _apply_fill_balances(self, request: OrderRequest, filled: float) -> None:
        if request.market_type != "SPOT":
            return
        asset = self._base_asset(request.symbol)
        bal = self.spot_balances.get(asset) or ExchangeSpotBalance(asset=asset, free=0.0, locked=0.0, total=0.0)
        usdt = self.spot_balances["USDT"]
        px = request.price or self._price(request.symbol)
        if request.side == "BUY":
            cost = filled * px
            self.spot_balances["USDT"] = ExchangeSpotBalance(asset="USDT", free=max(0.0, usdt.free - cost), locked=usdt.locked, total=max(0.0, usdt.total - cost))
            self.spot_balances[asset] = ExchangeSpotBalance(asset=asset, free=bal.free + filled, locked=bal.locked, total=bal.total + filled)
        else:
            locked_used = min(bal.locked, filled)
            free_used = filled - locked_used
            new_locked = bal.locked - locked_used
            new_free = max(0.0, bal.free - free_used)
            self.spot_balances[asset] = ExchangeSpotBalance(asset=asset, free=new_free, locked=new_locked, total=new_free + new_locked)
            proceeds = filled * px
            self.spot_balances["USDT"] = ExchangeSpotBalance(asset="USDT", free=usdt.free + proceeds, locked=usdt.locked, total=usdt.total + proceeds)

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

    def get_order_by_client_id(self, symbol: str, client_order_id: str, *, market_type: str = "SPOT") -> OrderResult | None:
        oid = self._client_index.get(client_order_id)
        if oid is None:
            return None
        return self.orders.get(oid)

    def cancel_order(self, symbol: str, exchange_order_id: str, *, market_type: str = "SPOT") -> OrderResult:
        order = self.orders[exchange_order_id]
        if order.status == "FILLED":
            return order
        remaining = max(0.0, float(order.requested_quantity) - float(order.filled_quantity or 0))
        if order.market_type == "SPOT" and order.order_type == "STOP_LOSS_LIMIT":
            self._unlock_spot(order.symbol, remaining)
        updated = order.model_copy(update={"status": "CANCELED"})
        self.orders[exchange_order_id] = updated
        self.cancelled.append(exchange_order_id)
        return updated

    def get_balance(self, asset: str) -> float:
        if asset == "USDT":
            return float(self.spot_balances["USDT"].free)
        bal = self.spot_balances.get(asset)
        return float(bal.free) if bal else 0.0

    def get_spot_balances(self, assets: list[str] | None = None, *, raise_on_error: bool = False) -> list[ExchangeSpotBalance]:
        if self.fail_spot_balances:
            if raise_on_error:
                raise PermanentExchangeError("simulated spot balances failure")
            return []
        wanted = assets or ["BTC", "ETH", "USDT"]
        return [self.spot_balances[a] for a in wanted if a in self.spot_balances]

    def get_futures_positions(self, symbols: list[str] | None = None, *, raise_on_error: bool = False) -> list[ExchangeFuturesPosition]:
        if self.fail_futures_positions:
            if raise_on_error:
                raise PermanentExchangeError("simulated futures positions failure")
            return []
        wanted = set(symbols or ["BTCUSDT", "ETHUSDT"])
        return [p for p in self.futures_positions if p.symbol in wanted and p.quantity > 0]

    def get_account_permissions(self, *, raise_on_error: bool = False) -> dict | None:
        return dict(self.permissions)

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

    def list_open_orders(self, *, market_type: str = "SPOT", raise_on_error: bool = False) -> list[OrderResult]:
        if self.fail_list_open_orders:
            if raise_on_error:
                raise PermanentExchangeError("simulated list_open_orders failure")
            return []
        return [o for o in self.orders.values() if o.status in {"NEW", "PARTIALLY_FILLED"} and (o.market_type or "SPOT") == market_type]

    def is_hedge_mode(self) -> bool:
        return self.hedge_mode
