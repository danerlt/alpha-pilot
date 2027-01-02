"""Binance REST adapter on top of python-binance.

testnet/mainnet selection via constructor; the business layer never sees the
distinction.

Every REST call passes through:
  1. RateLimiter.acquire (token bucket, Binance weight limit 1200/min)
  2. @with_retry decorator (exponential backoff for 5xx / 429 / timeout)

BinanceAPIException is mapped to our error hierarchy:
  - status 5xx, 429, or BinanceRequestException → ExchangeTemporarilyUnavailable
  - other 4xx → PermanentExchangeError
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

from binance.client import Client
from binance.exceptions import BinanceAPIException, BinanceRequestException

from src.core.exchange.adapter import ExchangeAdapter
from src.core.exchange.rate_limiter import RateLimiter
from src.core.exchange.retry import (
    ExchangeTemporarilyUnavailable,
    PermanentExchangeError,
    with_retry,
)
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

logger = logging.getLogger(__name__)

# 应用层用 CROSS；币安 USDT-M 合约 API 的全仓枚举是 CROSSED。
_BINANCE_MARGIN_TYPE_MAP = {
    "ISOLATED": "ISOLATED",
    "CROSS": "CROSSED",
    "CROSSED": "CROSSED",
}


def fmt_decimal(val) -> str:
    """非科学计数法字符串，杜绝 1e-05 触发币安 -1100。"""
    return format(Decimal(str(val)).normalize(), "f")


def to_binance_margin_type(margin_mode: str) -> str:
    """把调用方传入的保证金模式映射为币安合约 ``marginType``。

    ``CROSS`` / ``CROSSED`` 都发给币安 ``CROSSED``；``ISOLATED`` 原样发送。
    未知值仅做大写归一，保持原有透传行为。
    """
    key = str(margin_mode).strip().upper()
    return _BINANCE_MARGIN_TYPE_MAP.get(key, key)


# python-binance interval constants for the timeframes V0.1 uses.
_TIMEFRAME_MAP = {
    "1m": Client.KLINE_INTERVAL_1MINUTE,
    "5m": Client.KLINE_INTERVAL_5MINUTE,
    "15m": Client.KLINE_INTERVAL_15MINUTE,
    "1h": Client.KLINE_INTERVAL_1HOUR,
    "4h": Client.KLINE_INTERVAL_4HOUR,
    "1d": Client.KLINE_INTERVAL_1DAY,
}


def _map_binance_error(exc: Exception) -> Exception:
    if isinstance(exc, BinanceRequestException):
        return ExchangeTemporarilyUnavailable(str(exc))
    if isinstance(exc, BinanceAPIException):
        status = getattr(exc, "status_code", 0) or 0
        if status >= 500 or status == 429:
            return ExchangeTemporarilyUnavailable(f"{status}: {exc}")
        return PermanentExchangeError(f"{status}: {exc}")
    return exc


class BinanceAdapter(ExchangeAdapter):
    def __init__(
        self,
        *,
        api_key: str,
        api_secret: str,
        trading_mode: Literal["testnet", "mainnet"],
        _client_override=None,  # test hook — do not use outside unit tests
    ):
        self._trading_mode = trading_mode
        testnet = trading_mode == "testnet"
        self._client = _client_override or Client(api_key, api_secret, testnet=testnet)
        # Binance weight limit: 1200/min → refill 20/s.
        self._limiter = RateLimiter(capacity=1200, refill_per_second=20)
        self._hedge_mode: bool | None = None

    @property
    def trading_mode(self) -> Literal["testnet", "mainnet"]:
        return self._trading_mode

    # --------------------------------------------------------------
    # Market data
    # --------------------------------------------------------------

    @with_retry(retries=3, base_delay=0.5, max_delay=8.0)
    def get_ticker(self, symbol: str, *, market_type: str = "SPOT") -> Ticker:
        self._limiter.acquire(1)
        try:
            if market_type == "SPOT":
                raw = self._client.get_symbol_ticker(symbol=symbol)
                price = float(raw["price"])
            else:
                raw = self._client.futures_symbol_ticker(symbol=symbol)
                price = float(raw["price"] if isinstance(raw, dict) else raw[0]["price"])
        except Exception as e:
            raise _map_binance_error(e) from e
        return Ticker(
            symbol=symbol,
            price=price,
            fetched_at=datetime.now(timezone.utc),
        )

    @with_retry(retries=3, base_delay=0.5, max_delay=8.0)
    def get_klines(
        self,
        symbol: str,
        timeframe: str,
        *,
        limit: int = 300,
        end_time: int | None = None,
        market_type: str = "SPOT",
    ) -> list[Kline]:
        interval = _TIMEFRAME_MAP[timeframe]
        # Weight varies by limit; 5 is a safe default for limits up to ~500.
        self._limiter.acquire(5)
        try:
            if market_type == "SPOT":
                raw = self._client.get_klines(
                    symbol=symbol, interval=interval, limit=limit, endTime=end_time
                )
            else:
                raw = self._client.futures_klines(
                    symbol=symbol, interval=interval, limit=limit, endTime=end_time
                )
        except Exception as e:
            raise _map_binance_error(e) from e

        klines: list[Kline] = []
        for row in raw:
            klines.append(
                Kline(
                    symbol=symbol,
                    timeframe=timeframe,
                    open_time=datetime.fromtimestamp(row[0] / 1000, tz=timezone.utc),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[5]),
                )
            )
        return klines

    def get_ticker_24h(self, symbol: str, *, market_type: str = "SPOT") -> Ticker24h | None:
        """24h 行情统计; 失败静默返 None (装饰性数据, 不重试不上抛)。"""
        try:
            self._limiter.acquire(1)
            if market_type == "SPOT":
                raw = self._client.get_ticker(symbol=symbol)
            else:
                raw = self._client.futures_ticker(symbol=symbol)
                if isinstance(raw, list):
                    raw = raw[0]
            return Ticker24h(
                symbol=raw["symbol"],
                last_price=float(raw["lastPrice"]),
                price_change_pct=float(raw["priceChangePercent"]) / 100.0,
                high_24h=float(raw["highPrice"]),
                low_24h=float(raw["lowPrice"]),
                volume_24h=float(raw["volume"]),
                quote_volume_24h=float(raw["quoteVolume"]),
            )
        except Exception:
            logger.warning("get_ticker_24h failed for %s (non-fatal)", symbol, exc_info=True)
            return None

    def get_futures_metrics(self, symbol: str) -> FuturesMetrics | None:
        """USDT-M 公共指标 (标记价/资金费率/OI); 失败静默返 None。

        交易链路是现货, 这里只借合约公共端点给行情页取装饰性指标
        (handoff P2 口径决策, 见 worklog 20260705)。
        """
        try:
            self._limiter.acquire(1)
            raw = self._client.futures_mark_price(symbol=symbol)
        except Exception:
            logger.warning("futures_mark_price failed for %s (non-fatal)", symbol, exc_info=True)
            return None
        next_funding = None
        ts = raw.get("nextFundingTime")
        if ts:
            next_funding = datetime.fromtimestamp(int(ts) / 1000, tz=timezone.utc)
        open_interest = None
        try:
            self._limiter.acquire(1)
            oi_raw = self._client.futures_open_interest(symbol=symbol)
            open_interest = float(oi_raw["openInterest"])
        except Exception:
            logger.warning("futures_open_interest failed for %s (non-fatal)", symbol, exc_info=True)
        return FuturesMetrics(
            symbol=symbol,
            mark_price=float(raw["markPrice"]) if raw.get("markPrice") else None,
            index_price=float(raw["indexPrice"]) if raw.get("indexPrice") else None,
            funding_rate=float(raw["lastFundingRate"]) if raw.get("lastFundingRate") else None,
            next_funding_time=next_funding,
            open_interest=open_interest,
        )

    # --------------------------------------------------------------
    # Orders
    # --------------------------------------------------------------

    def submit_order(self, request: OrderRequest, *, retry_on_transient: bool = True) -> OrderResult:
        if retry_on_transient:
            return self._submit_order_retrying(request)
        return self._submit_order_once(request)

    @with_retry(retries=3, base_delay=0.5, max_delay=8.0)
    def _submit_order_retrying(self, request: OrderRequest) -> OrderResult:
        return self._submit_order_once(request)

    def _submit_order_once(self, request: OrderRequest) -> OrderResult:
        self._limiter.acquire(1)
        kwargs = {
            "symbol": request.symbol,
            "side": request.side,
            "type": request.order_type,
            "quantity": fmt_decimal(request.quantity),
        }
        if request.order_type in {"LIMIT", "STOP_LOSS_LIMIT"}:
            kwargs["timeInForce"] = request.time_in_force or "GTC"
            if request.price is not None:
                kwargs["price"] = fmt_decimal(request.price)
        if request.stop_price is not None:
            kwargs["stopPrice"] = fmt_decimal(request.stop_price)
        if request.working_type:
            kwargs["workingType"] = request.working_type
        if request.client_order_id:
            kwargs["newClientOrderId"] = request.client_order_id
        try:
            if request.market_type == "SPOT":
                raw = self._client.create_order(**kwargs)
            else:
                hedge_side = self.is_hedge_mode() and request.position_side in {"LONG", "SHORT"}
                if hedge_side:
                    kwargs["positionSide"] = request.position_side
                elif request.reduce_only:
                    kwargs["reduceOnly"] = True
                if request.close_position:
                    kwargs["closePosition"] = True
                raw = self._client.futures_create_order(**kwargs)
        except Exception as e:
            raise _map_binance_error(e) from e
        return self._parse_order(raw, market_type=request.market_type)

    @with_retry(retries=3, base_delay=0.5, max_delay=8.0)
    def get_order(self, symbol: str, exchange_order_id: str, *, market_type: str = "SPOT") -> OrderResult:
        self._limiter.acquire(1)
        try:
            if market_type == "SPOT":
                raw = self._client.get_order(symbol=symbol, orderId=int(exchange_order_id))
            else:
                raw = self._client.futures_get_order(symbol=symbol, orderId=int(exchange_order_id))
        except Exception as e:
            raise _map_binance_error(e) from e
        return self._parse_order(raw, market_type=market_type)

    def get_order_by_client_id(self, symbol: str, client_order_id: str, *, market_type: str = "SPOT") -> OrderResult | None:
        self._limiter.acquire(1)
        try:
            if market_type == "SPOT":
                raw = self._client.get_order(symbol=symbol, origClientOrderId=client_order_id)
            else:
                raw = self._client.futures_get_order(symbol=symbol, origClientOrderId=client_order_id)
        except Exception as e:
            mapped = _map_binance_error(e)
            if "-2013" in str(e) or "Order does not exist" in str(e):
                return None
            raise mapped from e
        return self._parse_order(raw, market_type=market_type)

    @with_retry(retries=3, base_delay=0.5, max_delay=8.0)
    def cancel_order(self, symbol: str, exchange_order_id: str, *, market_type: str = "SPOT") -> OrderResult:
        self._limiter.acquire(1)
        try:
            if market_type == "SPOT":
                raw = self._client.cancel_order(symbol=symbol, orderId=int(exchange_order_id))
            else:
                raw = self._client.futures_cancel_order(symbol=symbol, orderId=int(exchange_order_id))
        except Exception as e:
            raise _map_binance_error(e) from e
        return self._parse_order(raw, market_type=market_type)

    def is_hedge_mode(self) -> bool:
        if self._hedge_mode is not None:
            return self._hedge_mode
        try:
            self._limiter.acquire(1)
            raw = self._client.futures_get_position_mode()
            dual = raw.get("dualSidePosition") if isinstance(raw, dict) else raw
            self._hedge_mode = bool(dual) and str(dual).lower() not in {"false", "0"}
        except Exception:
            logger.warning("futures_get_position_mode failed; assume one-way", exc_info=True)
            self._hedge_mode = False
        return self._hedge_mode

    # --------------------------------------------------------------
    # Account
    # --------------------------------------------------------------

    @with_retry(retries=3, base_delay=0.5, max_delay=8.0)
    def get_balance(self, asset: str) -> float:
        self._limiter.acquire(10)  # account endpoint is weight 10
        try:
            raw = self._client.get_asset_balance(asset=asset)
        except Exception as e:
            raise _map_binance_error(e) from e
        if not raw:
            return 0.0
        return float(raw.get("free", 0.0))

    def get_account_permissions(self, *, raise_on_error: bool = False) -> dict | None:
        """API Key 权限探测 (handoff 3.6)。

        主网用 /sapi/v1/account/apiRestrictions 读 **API Key 真实权限**
        (enableReading / enableSpotAndMarginTrading / enableWithdrawals) —
        这才是 Key 的授权位。**不能**用 spot account 的 canTrade/canWithdraw:
        那是**账户状态** (账户没被冻结基本恒为 true), 与 Key 是否勾选提现权限无关,
        用它会把"没开提现权限的 Key"误报为"带提现权限"。

        测试网 (testnet.binance.vision) 不支持 sapi 端点, 回退 spot account 探测
        read/trade; withdraw 无法从 Key 层判断 → 保守 False 不误报 (测试网本就不能真提现)。

        默认吞异常返回 None (决策链探测权限时不因交易所抖动崩溃)。
        raise_on_error=True 时把真实异常上抛 — 供设置页「测试连接」透出具体原因
        (币安错误码 -2014 格式无效 / -2015 无效或 IP 白名单 / -1021 时间戳偏移 等)。
        """
        try:
            self._limiter.acquire(10)
            if self._trading_mode == "mainnet":
                perm = self._client.get_account_api_permissions()
                return {
                    "read": bool(perm.get("enableReading", True)),
                    "trade": bool(perm.get("enableSpotAndMarginTrading")),
                    "withdraw": bool(perm.get("enableWithdrawals")),
                    "futures": bool(perm.get("enableFutures")),
                }
            raw = self._client.get_account()
            futures_ok = False
            try:
                self._client.futures_account_balance()
                futures_ok = True
            except Exception:
                futures_ok = False
            return {
                "read": True,
                "trade": bool(raw.get("canTrade")),
                "withdraw": False,
                "futures": futures_ok,
            }
        except Exception:
            logger.warning("get_account_permissions failed (non-fatal)", exc_info=True)
            if raise_on_error:
                raise
            return None

    def get_exchange_filters(self, symbol: str, *, market_type: str = "SPOT") -> ExchangeFilters | None:
        try:
            self._limiter.acquire(10)
            info = self._client.get_exchange_info() if market_type == "SPOT" else self._client.futures_exchange_info()
        except Exception:
            logger.warning("get_exchange_filters failed for %s %s (non-fatal)", symbol, market_type, exc_info=True)
            return None
        for item in info.get("symbols", []):
            if item.get("symbol") != symbol:
                continue
            filters = {f.get("filterType"): f for f in item.get("filters", [])}
            lot = filters.get("LOT_SIZE") or {}
            price = filters.get("PRICE_FILTER") or {}
            notional = filters.get("MIN_NOTIONAL") or filters.get("NOTIONAL") or {}
            min_notional = float(notional.get("minNotional") or notional.get("notional") or 0)
            return ExchangeFilters(
                symbol=symbol, market_type=market_type, status=str(item.get("status") or "UNKNOWN"),
                step_size=float(lot.get("stepSize") or 0.00000001),
                tick_size=float(price.get("tickSize") or 0.00000001),
                min_qty=float(lot.get("minQty") or 0),
                min_notional=min_notional,
            )
        return None

    def get_futures_wallet(self) -> FuturesWallet | None:
        try:
            self._limiter.acquire(5)
            bals = self._client.futures_account_balance()
            usdt = next((b for b in bals if b.get("asset") == "USDT"), None)
            acc = self._client.futures_account()
            return FuturesWallet(
                wallet_usdt=float((usdt or {}).get("balance") or 0),
                available_usdt=float((usdt or {}).get("availableBalance") or 0),
                margin_used=float(acc.get("totalInitialMargin") or 0),
                unrealized_pnl=float(acc.get("totalUnrealizedProfit") or 0),
            )
        except Exception:
            logger.warning("get_futures_wallet failed (non-fatal)", exc_info=True)
            return None

    def set_leverage(self, symbol: str, leverage: int) -> None:
        self._limiter.acquire(1)
        try:
            self._client.futures_change_leverage(symbol=symbol, leverage=int(leverage))
        except Exception as e:
            raise _map_binance_error(e) from e

    def set_margin_mode(self, symbol: str, margin_mode: str) -> None:
        self._limiter.acquire(1)
        try:
            self._client.futures_change_margin_type(symbol=symbol, marginType=to_binance_margin_type(margin_mode))
        except Exception as e:
            mapped = _map_binance_error(e)
            # -4046: No need to change margin type
            if "No need to change margin type" in str(e) or "-4046" in str(e):
                return
            raise mapped from e

    def get_leverage_bracket_cap(self, symbol: str) -> float | None:
        try:
            self._limiter.acquire(1)
            raw = self._client.futures_leverage_bracket(symbol=symbol)
            rows = raw if isinstance(raw, list) else [raw]
            caps = []
            for row in rows:
                for br in row.get("brackets", []):
                    caps.append(float(br.get("initialLeverage") or 0))
            return max(caps) if caps else None
        except Exception:
            logger.warning("get_leverage_bracket_cap failed for %s (non-fatal)", symbol, exc_info=True)
            return None

    def get_funding_income(self, symbol: str | None = None) -> list[FundingIncome]:
        try:
            self._limiter.acquire(5)
            kwargs = {"incomeType": "FUNDING_FEE", "limit": 100}
            if symbol:
                kwargs["symbol"] = symbol
            rows = self._client.futures_income_history(**kwargs)
            out: list[FundingIncome] = []
            for row in rows or []:
                ts = int(row.get("time") or 0)
                out.append(FundingIncome(
                    symbol=row.get("symbol") or (symbol or ""),
                    rate=0.0,
                    payment_usdt=float(row.get("income") or 0),
                    funding_time=datetime.fromtimestamp(ts / 1000, tz=timezone.utc) if ts else datetime.now(timezone.utc),
                ))
            return out
        except Exception:
            logger.warning("get_funding_income failed (non-fatal)", exc_info=True)
            return []

    def list_open_orders(self, *, market_type: str = "SPOT", raise_on_error: bool = False) -> list[OrderResult]:
        try:
            self._limiter.acquire(5)
            raw = self._client.get_open_orders() if market_type == "SPOT" else self._client.futures_get_open_orders()
            return [self._parse_order(item, market_type=market_type) for item in raw or []]
        except Exception as e:
            logger.warning("list_open_orders failed (non-fatal)", exc_info=True)
            if raise_on_error:
                raise _map_binance_error(e) from e
            return []

    def get_spot_balances(self, assets: list[str] | None = None, *, raise_on_error: bool = False) -> list[ExchangeSpotBalance]:
        wanted = set(assets or ["BTC", "ETH", "USDT"])
        try:
            self._limiter.acquire(10)
            raw = self._client.get_account()
            out: list[ExchangeSpotBalance] = []
            for row in raw.get("balances") or []:
                asset = str(row.get("asset") or "")
                if asset not in wanted:
                    continue
                free = float(row.get("free") or 0)
                locked = float(row.get("locked") or 0)
                out.append(ExchangeSpotBalance(asset=asset, free=free, locked=locked, total=free + locked))
            return out
        except Exception as e:
            logger.warning("get_spot_balances failed (non-fatal)", exc_info=True)
            if raise_on_error:
                raise _map_binance_error(e) from e
            return []

    def get_futures_positions(self, symbols: list[str] | None = None, *, raise_on_error: bool = False) -> list[ExchangeFuturesPosition]:
        wanted = set(symbols or ["BTCUSDT", "ETHUSDT"])
        try:
            self._limiter.acquire(5)
            rows = self._client.futures_position_information()
            out: list[ExchangeFuturesPosition] = []
            for row in rows or []:
                symbol = str(row.get("symbol") or "")
                amt = float(row.get("positionAmt") or 0)
                if symbol not in wanted or abs(amt) <= 0:
                    continue
                margin_raw = str(row.get("marginType") or "isolated").upper()
                margin_mode = "CROSS" if margin_raw in {"CROSS", "CROSSED"} else "ISOLATED"
                out.append(ExchangeFuturesPosition(
                    symbol=symbol,
                    position_side="LONG" if amt > 0 else "SHORT",
                    quantity=abs(amt),
                    entry_price=float(row.get("entryPrice") or 0),
                    mark_price=float(row.get("markPrice") or 0),
                    unrealized_pnl=float(row.get("unRealizedProfit") or 0),
                    leverage=float(row.get("leverage") or 1),
                    margin_mode=margin_mode,  # type: ignore[arg-type]
                    isolated_margin=float(row.get("isolatedMargin") or 0),
                    liquidation_price=float(row.get("liquidationPrice") or 0),
                ))
            return out
        except Exception as e:
            logger.warning("get_futures_positions failed (non-fatal)", exc_info=True)
            if raise_on_error:
                raise _map_binance_error(e) from e
            return []

    # --------------------------------------------------------------
    # Helpers
    # --------------------------------------------------------------

    @staticmethod
    def _parse_order(raw: dict, *, market_type: str = "SPOT") -> OrderResult:
        filled = float(raw.get("executedQty", 0) or 0)
        quote = float(raw.get("cummulativeQuoteQty", 0) or raw.get("cumQuote", 0) or 0)
        avg_price = quote / filled if filled > 0 and quote > 0 else None
        if avg_price is None and raw.get("avgPrice"):
            try:
                avg_price = float(raw["avgPrice"]) or None
            except (TypeError, ValueError):
                avg_price = None
        status = raw.get("status", "NEW")
        if status == "EXPIRED_IN_MATCH":
            status = "EXPIRED"
        elif status == "PENDING_CANCEL":
            status = "NEW"
        if status not in {"NEW", "FILLED", "PARTIALLY_FILLED", "CANCELED", "REJECTED", "EXPIRED"}:
            status = "NEW"
        order_type = raw.get("type", "MARKET")
        if order_type not in {"MARKET", "LIMIT", "STOP_MARKET", "STOP_LOSS_LIMIT", "TAKE_PROFIT_MARKET"}:
            order_type = "MARKET"
        stop_raw = raw.get("stopPrice")
        stop_price = None
        if stop_raw not in (None, "", "0", "0.0"):
            try:
                parsed_stop = float(stop_raw)
                if parsed_stop > 0:
                    stop_price = parsed_stop
            except (TypeError, ValueError):
                stop_price = None
        pos_side = raw.get("positionSide")
        if pos_side not in {"LONG", "SHORT"}:
            pos_side = None
        price_val = None
        if raw.get("price") not in (None, "", "0", "0.0"):
            try:
                price_val = float(raw.get("price"))
            except (TypeError, ValueError):
                price_val = None
        mt = market_type if market_type in {"SPOT", "USDM_PERP", "USDM_DELIVERY"} else "SPOT"
        return OrderResult(
            exchange_order_id=str(raw["orderId"]),
            symbol=raw["symbol"],
            side=raw["side"],
            order_type=order_type,  # type: ignore[arg-type]
            status=status,  # type: ignore[arg-type]
            requested_quantity=float(raw.get("origQty", 0) or 0),
            filled_quantity=filled,
            avg_fill_price=avg_price,
            client_order_id=raw.get("clientOrderId"),
            market_type=mt,  # type: ignore[arg-type]
            stop_price=stop_price,
            reduce_only=bool(raw.get("reduceOnly", False)),
            close_position=bool(raw.get("closePosition", False)),
            working_type=raw.get("workingType"),
            position_side=pos_side,  # type: ignore[arg-type]
            price=price_val,
        )
