"""离线 BTC/ETH K 线固件。不访问交易所。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.models.candle import Candle


def make_cycle_bars(n: int = 240, *, start: datetime | None = None, cycle: int = 18, up: float = 0.28, down: float = -0.10):
    start = start or datetime(2026, 1, 1, tzinfo=timezone.utc)
    bars = []
    price = 100.0
    for i in range(n):
        drift = up if (i // cycle) % 2 == 0 else down
        open_px = price
        close_px = max(1.0, price + drift)
        bars.append({
            "open_time": start + timedelta(hours=i),
            "open": open_px,
            "high": max(open_px, close_px) + 0.18,
            "low": min(open_px, close_px) - 0.18,
            "close": close_px,
            "volume": 10.0,
        })
        price = close_px
    return bars


def seed_candles(
    session, *, trading_mode: str = "testnet", symbols: list[str] | None = None,
    market_types: list[str] | None = None, timeframe: str = "1h", n: int = 240,
    start: datetime | None = None, account_id: int = 1,
) -> None:
    symbols = symbols or ["BTCUSDT", "ETHUSDT"]
    market_types = market_types or ["SPOT", "FUTURES"]
    bars = make_cycle_bars(n, start=start)
    for symbol in symbols:
        for market in market_types:
            for bar in bars:
                session.add(Candle(
                    account_id=account_id, trading_mode=trading_mode, symbol=symbol,
                    timeframe=timeframe, open_time=bar["open_time"], open=bar["open"],
                    high=bar["high"], low=bar["low"], close=bar["close"], volume=bar["volume"],
                    market_type=market,
                ))
    session.commit()
