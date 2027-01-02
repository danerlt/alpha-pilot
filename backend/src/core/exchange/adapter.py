"""Abstract ExchangeAdapter. Concrete implementations must not leak exchange-specific types."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Literal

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


class ExchangeAdapter(ABC):
    """Single abstraction over spot + USDT-M futures.

    trading_mode is fixed at construction time so the business layer never
    branches on testnet vs mainnet — an instance targets exactly one mode.
    """

    @abstractmethod
    def get_ticker(self, symbol: str, *, market_type: str = "SPOT") -> Ticker: ...

    @abstractmethod
    def get_klines(
        self,
        symbol: str,
        timeframe: str,
        *,
        limit: int = 300,
        end_time: int | None = None,
        market_type: str = "SPOT",
    ) -> list[Kline]: ...

    @abstractmethod
    def submit_order(self, request: OrderRequest, *, retry_on_transient: bool = True) -> OrderResult: ...

    @abstractmethod
    def get_order(self, symbol: str, exchange_order_id: str, *, market_type: str = "SPOT") -> OrderResult: ...

    @abstractmethod
    def cancel_order(self, symbol: str, exchange_order_id: str, *, market_type: str = "SPOT") -> OrderResult: ...

    @abstractmethod
    def get_balance(self, asset: str) -> float: ...

    @property
    @abstractmethod
    def trading_mode(self) -> Literal["testnet", "mainnet"]: ...

    def get_ticker_24h(self, symbol: str, *, market_type: str = "SPOT") -> Ticker24h | None:
        return None

    def get_futures_metrics(self, symbol: str) -> FuturesMetrics | None:
        return None

    def get_account_permissions(self, *, raise_on_error: bool = False) -> dict | None:
        """API Key 权限探测 (handoff 3.6): {read, trade, withdraw}; 不可用返 None。

        raise_on_error=True 时上抛真实异常 (供设置页测试连接透出具体原因)。
        """
        return None

    def get_exchange_filters(self, symbol: str, *, market_type: str = "SPOT") -> ExchangeFilters | None:
        return None

    def get_futures_wallet(self) -> FuturesWallet | None:
        return None

    def set_leverage(self, symbol: str, leverage: int) -> None:
        return None

    def set_margin_mode(self, symbol: str, margin_mode: str) -> None:
        return None

    def get_leverage_bracket_cap(self, symbol: str) -> float | None:
        return None

    def get_funding_income(self, symbol: str | None = None) -> list[FundingIncome]:
        return []

    def list_open_orders(self, *, market_type: str = "SPOT", raise_on_error: bool = False) -> list[OrderResult]:
        return []

    def get_spot_balances(self, assets: list[str] | None = None, *, raise_on_error: bool = False) -> list[ExchangeSpotBalance]:
        return []

    def get_futures_positions(self, symbols: list[str] | None = None, *, raise_on_error: bool = False) -> list[ExchangeFuturesPosition]:
        return []

    def get_order_by_client_id(self, symbol: str, client_order_id: str, *, market_type: str = "SPOT") -> OrderResult | None:
        return None

    def is_hedge_mode(self) -> bool:
        return False
