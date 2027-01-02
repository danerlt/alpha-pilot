"""纯因果、确定性的 BTC/ETH 历史行情回放。不调用 LLM，不访问交易所。"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.models.candle import Candle
from src.services.agent.trading_agent_spec import ALLOWED_SYMBOLS, ALLOWED_TIMEFRAMES
from src.services.lab.proposal_params import (
    INDICATOR_BOUNDS,
    REGIME_BOUNDS,
    WEIGHT_BOUNDS,
    validate_proposal_params,
)
from src.services.lab.whitelist import DEFAULT_PARAMS

ACCOUNT_ID = 1
GAP_RATIO_LIMIT = 0.05
EVALUATION_SCOPE_PROMPT = "params_only_prompt_not_replayed"
EVALUATION_SCOPE_PARAMS = "params_replay"
PROMPT_SCOPE_NOTE = "确定性回放仅验证标的/市场/周期与可学习参数，提示词/思路变更的真实效果须由影子运行验证"
SURVIVORSHIP_NOTE = "回放仅使用当前部署模式下本地 candles 表中的 BTC/ETH 已收盘 K 线，无法纳入已下架或跨模式样本。"
EVIDENCE_LIMITATIONS = [
    "仓库没有市场历史资金费率序列，永续资金费用固定基准费率估算。",
    "离线回放无法重演实时资金费率禁开仓阈值，该项由执行风控兜底。",
    PROMPT_SCOPE_NOTE,
]
TIMEFRAME_DELTA = {
    "1m": timedelta(minutes=1),
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "4h": timedelta(hours=4),
    "1d": timedelta(days=1),
}
FUNDING_HOURS = (0, 8, 16)


@dataclass
class ReplayBar:
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    close_time: datetime


@dataclass
class ReplayParams:
    ema_fast: int = 20
    ema_slow: int = 50
    rsi_period: int = 14
    atr_period: int = 14
    rsi_long_max: float = 70.0
    rsi_short_min: float = 30.0
    min_volatility: float = 0.0
    max_volatility: float = 0.15
    min_trend_gap_pct: float = 0.001
    trend: float = 1.0
    momentum: float = 1.0
    size_scale: float = 1.0
    sl_mult: float = 1.0
    tp_mult: float = 1.0

    @property
    def warmup_bars(self) -> int:
        return max(self.ema_slow, self.rsi_period, self.atr_period, 20)

    @property
    def signal_weight(self) -> float:
        return min(max((self.trend + self.momentum) / 2.0, 0.0), 1.0)

    @property
    def effective_size(self) -> float:
        return min(self.size_scale * self.signal_weight, 1.0)


@dataclass
class _Trade:
    side: str
    entry_price: float
    entry_time: datetime
    atr_entry: float
    sl: float
    tp: float
    net_ret: float = 0.0
    exit_price: float = 0.0
    exit_time: datetime | None = None
    exit_reason: str = ""
    funding_cost: float = 0.0
    trade_cost: float = 0.0


@dataclass
class _WindowState:
    equity: float = 1.0
    peak: float = 1.0
    max_dd: float = 0.0
    realized: float = 0.0
    position: _Trade | None = None
    pending_signal: str | None = None
    trades: list[_Trade] = field(default_factory=list)
    total_cost: float = 0.0
    total_funding: float = 0.0
    equity_curve: list[float] = field(default_factory=list)


def _aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _to_float(value: Any) -> float:
    return float(value)


def timeframe_delta(timeframe: str) -> timedelta:
    if timeframe not in TIMEFRAME_DELTA:
        raise ValueError(f"unsupported timeframe: {timeframe}")
    return TIMEFRAME_DELTA[timeframe]


def normalize_market_type(market_type: str) -> str:
    raw = str(market_type or "").strip().upper()
    if raw in {"SPOT"}:
        return "SPOT"
    if raw in {"FUTURES", "USDM_PERP", "PERP"}:
        return "FUTURES"
    return raw


def resolve_replay_params(raw: dict[str, Any] | None) -> ReplayParams:
    payload = dict(raw or {})
    overlay = {key: payload[key] for key in payload if key in {
        "indicator_params", "strategy_weights", "regime_thresholds", "size_scale", "sl_mult", "tp_mult",
    }}
    if overlay:
        try:
            validate_proposal_params(overlay)
        except Exception:
            # 回放侧对历史候选做宽松合并：非法子键回落到默认，避免旧数据把回放打成 500。
            overlay = _sanitize_overlay(overlay)
    indicator = overlay.get("indicator_params") if isinstance(overlay.get("indicator_params"), dict) else {}
    regime = overlay.get("regime_thresholds") if isinstance(overlay.get("regime_thresholds"), dict) else {}
    weights = overlay.get("strategy_weights") if isinstance(overlay.get("strategy_weights"), dict) else {}
    size_scale = _bounded_or_default(overlay.get("size_scale", DEFAULT_PARAMS["size_scale"]), 1.0, lo=0.0, hi=1.0, exclusive_lo=True)
    sl_mult = _bounded_or_default(overlay.get("sl_mult", DEFAULT_PARAMS["sl_mult"]), 1.0, lo=0.5, hi=5.0)
    tp_mult = _bounded_or_default(overlay.get("tp_mult", DEFAULT_PARAMS["tp_mult"]), 1.0, lo=0.5, hi=10.0)
    params = ReplayParams(
        ema_fast=int(indicator.get("ema_fast", INDICATOR_BOUNDS["ema_fast"][3])),
        ema_slow=int(indicator.get("ema_slow", INDICATOR_BOUNDS["ema_slow"][3])),
        rsi_period=int(indicator.get("rsi_period", INDICATOR_BOUNDS["rsi_period"][3])),
        atr_period=int(indicator.get("atr_period", INDICATOR_BOUNDS["atr_period"][3])),
        rsi_long_max=float(indicator.get("rsi_long_max", INDICATOR_BOUNDS["rsi_long_max"][3])),
        rsi_short_min=float(indicator.get("rsi_short_min", INDICATOR_BOUNDS["rsi_short_min"][3])),
        min_volatility=float(regime.get("min_volatility", REGIME_BOUNDS["min_volatility"][3])),
        max_volatility=float(regime.get("max_volatility", REGIME_BOUNDS["max_volatility"][3])),
        min_trend_gap_pct=float(regime.get("min_trend_gap_pct", REGIME_BOUNDS["min_trend_gap_pct"][3])),
        trend=float(weights.get("trend", WEIGHT_BOUNDS["trend"][3])),
        momentum=float(weights.get("momentum", WEIGHT_BOUNDS["momentum"][3])),
        size_scale=size_scale,
        sl_mult=sl_mult,
        tp_mult=tp_mult,
    )
    if params.ema_fast >= params.ema_slow:
        params.ema_fast, params.ema_slow = 20, 50
    if params.min_volatility >= params.max_volatility:
        params.min_volatility, params.max_volatility = 0.0, 0.15
    return params


def _sanitize_overlay(overlay: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in overlay.items():
        try:
            clean.update(validate_proposal_params({key: value}))
        except Exception:
            continue
    return clean


def _bounded_or_default(value: Any, default: float, *, lo: float, hi: float, exclusive_lo: bool = False) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(number):
        return default
    if exclusive_lo:
        if number <= lo or number > hi:
            return default
    elif number < lo or number > hi:
        return default
    return number


def candles_fingerprint(bars: list[ReplayBar]) -> str:
    rows = [
        [_aware(bar.open_time).isoformat(), bar.open, bar.high, bar.low, bar.close, bar.volume]
        for bar in bars
    ]
    blob = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def count_btc_eth_candles(session: Session, *, trading_mode: str, account_id: int = ACCOUNT_ID) -> int:
    total = session.execute(
        select(func.count())
        .select_from(Candle)
        .where(Candle.account_id == account_id)
        .where(Candle.trading_mode == trading_mode)
        .where(Candle.symbol.in_(tuple(ALLOWED_SYMBOLS)))
    ).scalar()
    return int(total or 0)


def load_closed_bars(
    session: Session, *, trading_mode: str, symbol: str, market_type: str, timeframe: str,
    as_of: datetime | None = None, account_id: int = ACCOUNT_ID,
) -> list[ReplayBar]:
    as_of_utc = _aware(as_of or datetime.now(tz=timezone.utc))
    delta = timeframe_delta(timeframe)
    rows = list(
        session.execute(
            select(Candle)
            .where(Candle.account_id == account_id)
            .where(Candle.trading_mode == trading_mode)
            .where(Candle.symbol == symbol)
            .where(Candle.market_type == market_type)
            .where(Candle.timeframe == timeframe)
            .order_by(Candle.open_time.asc(), Candle.id.asc())
        )
        .scalars()
    )
    dedup: dict[datetime, Candle] = {}
    for row in rows:
        key = _aware(row.open_time)
        prev = dedup.get(key)
        if prev is None or int(row.id) >= int(prev.id):
            dedup[key] = row
    bars: list[ReplayBar] = []
    for open_time in sorted(dedup):
        row = dedup[open_time]
        close_time = open_time + delta
        if close_time > as_of_utc:
            continue
        bars.append(ReplayBar(
            open_time=open_time, open=_to_float(row.open), high=_to_float(row.high),
            low=_to_float(row.low), close=_to_float(row.close), volume=_to_float(row.volume),
            close_time=close_time,
        ))
    return bars


def gap_count(bars: list[ReplayBar], timeframe: str) -> int:
    delta = timeframe_delta(timeframe)
    count = 0
    for prev, cur in zip(bars, bars[1:]):
        if cur.open_time - prev.open_time > delta:
            count += 1
    return count


def _ema_series(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if period <= 0 or len(values) < period:
        return out
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    alpha = 2.0 / (period + 1.0)
    prev = seed
    for idx in range(period, len(values)):
        prev = values[idx] * alpha + prev * (1.0 - alpha)
        out[idx] = prev
    return out


def _rsi_series(closes: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    if period <= 0 or len(closes) <= period:
        return out
    gains = 0.0
    losses = 0.0
    for idx in range(1, period + 1):
        change = closes[idx] - closes[idx - 1]
        if change >= 0:
            gains += change
        else:
            losses -= change
    avg_gain = gains / period
    avg_loss = losses / period
    out[period] = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))
    for idx in range(period + 1, len(closes)):
        change = closes[idx] - closes[idx - 1]
        gain = max(change, 0.0)
        loss = max(-change, 0.0)
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        out[idx] = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))
    return out


def _atr_series(bars: list[ReplayBar], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(bars)
    if period <= 0 or len(bars) <= period:
        return out
    trs: list[float] = [bars[0].high - bars[0].low]
    for idx in range(1, len(bars)):
        prev_close = bars[idx - 1].close
        tr = max(bars[idx].high - bars[idx].low, abs(bars[idx].high - prev_close), abs(bars[idx].low - prev_close))
        trs.append(tr)
    seed = sum(trs[1:period + 1]) / period
    out[period] = seed
    prev = seed
    for idx in range(period + 1, len(bars)):
        prev = (prev * (period - 1) + trs[idx]) / period
        out[idx] = prev
    return out


def _vol_series(closes: list[float], window: int = 20) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    if len(closes) <= window:
        return out
    rets = [0.0]
    for idx in range(1, len(closes)):
        prev = closes[idx - 1]
        rets.append(0.0 if prev == 0 else (closes[idx] / prev) - 1.0)
    for idx in range(window, len(closes)):
        sample = rets[idx - window + 1: idx + 1]
        mean = sum(sample) / window
        var = sum((item - mean) ** 2 for item in sample) / (window - 1)
        out[idx] = math.sqrt(var)
    return out


def _finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


def compute_signal(bars: list[ReplayBar], idx: int, params: ReplayParams, indicators: dict[str, list[float | None]]) -> str:
    if idx < params.warmup_bars:
        return "HOLD"
    ema_fast = indicators["ema_fast"][idx]
    ema_slow = indicators["ema_slow"][idx]
    rsi = indicators["rsi"][idx]
    atr = indicators["atr"][idx]
    vol = indicators["vol_20"][idx]
    if not all(_finite(item) for item in (ema_fast, ema_slow, rsi, atr, vol)):
        return "HOLD"
    close = bars[idx].close
    if close == 0:
        return "HOLD"
    gap = abs(float(ema_fast) - float(ema_slow)) / close
    if float(ema_fast) > float(ema_slow) and gap >= params.min_trend_gap_pct and float(rsi) <= params.rsi_long_max:
        return "LONG_SIGNAL"
    if float(ema_fast) < float(ema_slow) and gap >= params.min_trend_gap_pct and float(rsi) >= params.rsi_short_min:
        return "SHORT_SIGNAL"
    return "HOLD"


def _indicators_for(bars: list[ReplayBar], params: ReplayParams) -> dict[str, list[float | None]]:
    closes = [bar.close for bar in bars]
    return {
        "ema_fast": _ema_series(closes, params.ema_fast),
        "ema_slow": _ema_series(closes, params.ema_slow),
        "rsi": _rsi_series(closes, params.rsi_period),
        "atr": _atr_series(bars, params.atr_period),
        "vol_20": _vol_series(closes, 20),
    }


def _settlement_count(entry_time: datetime, exit_time: datetime) -> int:
    start = _aware(entry_time)
    end = _aware(exit_time)
    if end <= start:
        return 0
    cursor = start.replace(minute=0, second=0, microsecond=0)
    if cursor <= start:
        cursor += timedelta(hours=1)
    count = 0
    while cursor <= end:
        if cursor.hour in FUNDING_HOURS:
            count += 1
        cursor += timedelta(hours=1)
    return count


def _funding_cost(*, market_type: str, side: str, effective_size: float, rate: float, entry_time: datetime, exit_time: datetime) -> float:
    if market_type != "FUTURES":
        return 0.0
    n_settlements = _settlement_count(entry_time, exit_time)
    if side == "LONG":
        return effective_size * rate * n_settlements
    return 0.0


def _raw_return(side: str, entry: float, exit_price: float) -> float:
    if entry == 0:
        return 0.0
    if side == "SHORT":
        return (entry - exit_price) / entry
    return (exit_price - entry) / entry


def _update_drawdown(state: _WindowState, mtm: float) -> None:
    state.peak = max(state.peak, mtm)
    if state.peak > 0:
        state.max_dd = max(state.max_dd, (state.peak - mtm) / state.peak)
    else:
        state.max_dd = max(state.max_dd, state.peak - mtm)
    state.equity_curve.append(mtm)


def _close_position(
    state: _WindowState, *, exit_price: float, exit_time: datetime, reason: str,
    market_type: str, params: ReplayParams, fee_rate: float, slippage: float, funding_rate: float,
) -> None:
    pos = state.position
    if pos is None:
        return
    trade_cost = params.effective_size * 2.0 * (fee_rate + slippage)
    funding = _funding_cost(
        market_type=market_type, side=pos.side, effective_size=params.effective_size,
        rate=funding_rate, entry_time=pos.entry_time, exit_time=exit_time,
    )
    net = params.effective_size * _raw_return(pos.side, pos.entry_price, exit_price) - trade_cost - funding
    pos.exit_price = exit_price
    pos.exit_time = exit_time
    pos.exit_reason = reason
    pos.trade_cost = trade_cost
    pos.funding_cost = funding
    pos.net_ret = net
    state.realized += net
    state.total_cost += trade_cost
    state.total_funding += funding
    state.trades.append(pos)
    state.position = None
    state.equity = 1.0 + state.realized
    _update_drawdown(state, state.equity)


def _open_position(
    state: _WindowState, *, side: str, price: float, when: datetime, atr_entry: float, params: ReplayParams,
) -> None:
    if side == "LONG":
        sl = price - atr_entry * params.sl_mult
        tp = price + atr_entry * params.tp_mult
    else:
        sl = price + atr_entry * params.sl_mult
        tp = price - atr_entry * params.tp_mult
    state.position = _Trade(side=side, entry_price=price, entry_time=when, atr_entry=atr_entry, sl=sl, tp=tp)


def _check_stop(
    state: _WindowState, bar: ReplayBar, *, market_type: str, params: ReplayParams,
    fee_rate: float, slippage: float, funding_rate: float,
) -> bool:
    pos = state.position
    if pos is None:
        return False
    if pos.side == "LONG":
        if bar.open <= pos.sl:
            _close_position(state, exit_price=bar.open, exit_time=bar.open_time, reason="stop_gap", market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate)
            return True
        if bar.low <= pos.sl:
            _close_position(state, exit_price=pos.sl, exit_time=bar.close_time, reason="stop", market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate)
            return True
        if bar.open >= pos.tp:
            _close_position(state, exit_price=bar.open, exit_time=bar.open_time, reason="tp_gap", market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate)
            return True
        if bar.high >= pos.tp:
            _close_position(state, exit_price=pos.tp, exit_time=bar.close_time, reason="tp", market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate)
            return True
        return False
    if bar.open >= pos.sl:
        _close_position(state, exit_price=bar.open, exit_time=bar.open_time, reason="stop_gap", market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate)
        return True
    if bar.high >= pos.sl:
        _close_position(state, exit_price=pos.sl, exit_time=bar.close_time, reason="stop", market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate)
        return True
    if bar.open <= pos.tp:
        _close_position(state, exit_price=bar.open, exit_time=bar.open_time, reason="tp_gap", market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate)
        return True
    if bar.low <= pos.tp:
        _close_position(state, exit_price=pos.tp, exit_time=bar.close_time, reason="tp", market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate)
        return True
    return False


def _apply_signal(
    state: _WindowState, *, signal: str, bar: ReplayBar, atr_entry: float, market_type: str,
    params: ReplayParams, fee_rate: float, slippage: float, funding_rate: float, close_only: bool = False,
) -> None:
    if signal not in {"LONG_SIGNAL", "SHORT_SIGNAL"}:
        return
    want = "LONG" if signal == "LONG_SIGNAL" else "SHORT"
    if market_type == "SPOT" and want == "SHORT":
        if state.position is not None and state.position.side == "LONG":
            _close_position(state, exit_price=bar.open, exit_time=bar.open_time, reason="reverse_close", market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate)
        return
    if state.position is None:
        if close_only:
            return
        _open_position(state, side=want, price=bar.open, when=bar.open_time, atr_entry=atr_entry, params=params)
        return
    if state.position.side == want:
        return
    _close_position(state, exit_price=bar.open, exit_time=bar.open_time, reason="reverse_close", market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate)
    if close_only:
        return
    _open_position(state, side=want, price=bar.open, when=bar.open_time, atr_entry=atr_entry, params=params)


def _mark_to_market(state: _WindowState, bar: ReplayBar, params: ReplayParams) -> None:
    if state.position is None:
        _update_drawdown(state, 1.0 + state.realized)
        return
    unreal = params.effective_size * _raw_return(state.position.side, state.position.entry_price, bar.close)
    _update_drawdown(state, 1.0 + state.realized + unreal)


def _metrics_from_state(state: _WindowState, *, market_type: str) -> dict[str, Any]:
    trades = state.trades
    wins = [t.net_ret for t in trades if t.net_ret > 0]
    losses = [t.net_ret for t in trades if t.net_ret < 0]
    profit_factor = None
    if trades and losses:
        profit_factor = (sum(wins) / abs(sum(losses))) if losses else None
    trimmed_net = None
    trimmed_dd = None
    if len(trades) >= 5:
        ordered = sorted(trades, key=lambda item: item.net_ret)
        kept = ordered[1:-1]
        trimmed_net = sum(item.net_ret for item in kept)
        equity = 1.0
        peak = 1.0
        dd = 0.0
        for item in kept:
            equity += item.net_ret
            peak = max(peak, equity)
            dd = max(dd, (peak - equity) / peak if peak > 0 else peak - equity)
        trimmed_dd = dd
    return {
        "net_return_pct": state.realized,
        "max_drawdown_pct": state.max_dd,
        "trade_count": len(trades),
        "win_rate": (len(wins) / len(trades)) if trades else None,
        "profit_factor": profit_factor,
        "avg_trade_return_pct": (sum(t.net_ret for t in trades) / len(trades)) if trades else None,
        "total_cost_pct": state.total_cost,
        "total_funding_cost_pct": None if market_type == "SPOT" else state.total_funding,
        "trimmed_net_return_pct": trimmed_net,
        "trimmed_max_drawdown_pct": trimmed_dd,
        "trades": [
            {
                "side": t.side, "entry_price": t.entry_price, "exit_price": t.exit_price,
                "entry_time": t.entry_time.isoformat(), "exit_time": t.exit_time.isoformat() if t.exit_time else None,
                "net_ret": t.net_ret, "exit_reason": t.exit_reason, "funding_cost": t.funding_cost,
            }
            for t in trades
        ],
    }


def replay_window(
    bars: list[ReplayBar], *, start_idx: int, end_idx: int, params: ReplayParams, market_type: str,
    fee_rate: float, slippage: float, funding_rate: float, emit_last_signal: bool,
) -> dict[str, Any]:
    """在 [start_idx, end_idx) 上回放。指标使用完整 bars 的因果序列。"""
    indicators = _indicators_for(bars, params)
    state = _WindowState()
    last_signal_idx = end_idx - 1
    for idx in range(start_idx, end_idx):
        bar = bars[idx]
        if state.pending_signal and idx > start_idx:
            atr_prev = indicators["atr"][idx - 1]
            if _finite(atr_prev) and params.signal_weight > 0:
                vol_prev = indicators["vol_20"][idx - 1]
                regime_ok = _finite(vol_prev) and params.min_volatility <= float(vol_prev) <= params.max_volatility
                reverse = state.position is not None and (
                    (state.position.side == "LONG" and state.pending_signal == "SHORT_SIGNAL")
                    or (state.position.side == "SHORT" and state.pending_signal == "LONG_SIGNAL")
                )
                if regime_ok or reverse:
                    _apply_signal(
                        state, signal=state.pending_signal, bar=bar, atr_entry=float(atr_prev),
                        market_type=market_type, params=params, fee_rate=fee_rate,
                        slippage=slippage, funding_rate=funding_rate, close_only=(not regime_ok),
                    )
        state.pending_signal = None
        _check_stop(state, bar, market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate)
        _mark_to_market(state, bar, params)
        can_signal = idx < last_signal_idx or emit_last_signal
        if not can_signal:
            continue
        signal = compute_signal(bars, idx, params, indicators)
        vol = indicators["vol_20"][idx]
        regime_block = (not _finite(vol)) or float(vol) < params.min_volatility or float(vol) > params.max_volatility
        if signal != "HOLD" and (params.signal_weight == 0.0 or (regime_block and state.position is None)):
            signal = "HOLD"
        if regime_block and state.position is not None and signal != "HOLD":
            reverse = (state.position.side == "LONG" and signal == "SHORT_SIGNAL") or (state.position.side == "SHORT" and signal == "LONG_SIGNAL")
            if not reverse:
                signal = "HOLD"
        state.pending_signal = None if signal == "HOLD" else signal
    if state.position is not None and end_idx > start_idx:
        last = bars[end_idx - 1]
        _close_position(
            state, exit_price=last.close, exit_time=last.close_time, reason="window_end",
            market_type=market_type, params=params, fee_rate=fee_rate, slippage=slippage, funding_rate=funding_rate,
        )
    metrics = _metrics_from_state(state, market_type=market_type)
    metrics["window"] = {
        "start": bars[start_idx].open_time.isoformat() if end_idx > start_idx else None,
        "end": bars[end_idx - 1].close_time.isoformat() if end_idx > start_idx else None,
        "bars": max(end_idx - start_idx, 0),
    }
    return metrics


def _slice_fail(reason: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = {"passed": False, "reason": reason, "failure_reason": reason}
    if extra:
        payload.update(extra)
    return payload


def evaluate_slice_gates(oos: dict[str, Any], baseline_oos: dict[str, Any], thresholds: dict[str, Any]) -> tuple[bool, str | None]:
    if int(oos.get("trade_count") or 0) < int(thresholds["history_oos_min_trades"]):
        return False, "insufficient_oos_trades"
    if float(oos["net_return_pct"]) < float(thresholds["history_oos_min_net_return"]):
        return False, "oos_net_return_below_min"
    if float(oos["net_return_pct"]) < float(baseline_oos["net_return_pct"]):
        return False, "oos_underperformed_baseline"
    if float(oos["max_drawdown_pct"]) > float(thresholds["history_oos_max_dd_abs"]):
        return False, "oos_drawdown_exceeded"
    dd_limit = float(baseline_oos["max_drawdown_pct"]) * (1.0 + float(thresholds["history_max_dd_rel"])) + 1e-12
    if float(oos["max_drawdown_pct"]) > dd_limit:
        return False, "oos_drawdown_worse_than_baseline"
    trimmed = oos.get("trimmed_net_return_pct")
    if trimmed is not None and float(trimmed) < -float(thresholds["history_oos_trimmed_loss_max"]):
        return False, "oos_trimmed_loss_exceeded"
    return True, None


def replay_slice(
    bars: list[ReplayBar], *, symbol: str, market_type: str, timeframe: str, params: dict[str, Any],
    baseline_params: dict[str, Any], thresholds: dict[str, Any],
) -> dict[str, Any]:
    min_candles = int(thresholds["history_min_candles"])
    if len(bars) < min_candles:
        return _slice_fail("insufficient_candle_samples", {
            "symbol": symbol, "market_type": market_type, "timeframe": timeframe,
            "candle_count": len(bars), "required_candles": min_candles,
            "candles_fingerprint": candles_fingerprint(bars) if bars else None,
        })
    gaps = gap_count(bars, timeframe)
    if len(bars) > 0 and (gaps / len(bars)) > GAP_RATIO_LIMIT:
        return _slice_fail("candle_data_gaps_exceeded", {
            "symbol": symbol, "market_type": market_type, "timeframe": timeframe,
            "gap_count": gaps, "candle_count": len(bars),
            "candles_fingerprint": candles_fingerprint(bars),
        })
    resolved = resolve_replay_params(params)
    baseline = resolve_replay_params(baseline_params)
    split_idx = int(len(bars) * float(thresholds["history_is_ratio"]))
    split_idx = min(max(split_idx, 1), len(bars) - 1)
    fee = float(thresholds["history_fee_rate"])
    slip = float(thresholds["history_slippage"])
    funding = float(thresholds["history_funding_rate_8h"])
    is_metrics = replay_window(
        bars, start_idx=0, end_idx=split_idx, params=resolved, market_type=market_type,
        fee_rate=fee, slippage=slip, funding_rate=funding, emit_last_signal=False,
    )
    oos_metrics = replay_window(
        bars, start_idx=split_idx, end_idx=len(bars), params=resolved, market_type=market_type,
        fee_rate=fee, slippage=slip, funding_rate=funding, emit_last_signal=False,
    )
    baseline_oos = replay_window(
        bars, start_idx=split_idx, end_idx=len(bars), params=baseline, market_type=market_type,
        fee_rate=fee, slippage=slip, funding_rate=funding, emit_last_signal=False,
    )
    oos_subwindows = None
    oos_len = len(bars) - split_idx
    if oos_len >= 40:
        mid = split_idx + oos_len // 2
        oos_subwindows = {
            "first_half": replay_window(
                bars, start_idx=split_idx, end_idx=mid, params=resolved, market_type=market_type,
                fee_rate=fee, slippage=slip, funding_rate=funding, emit_last_signal=False,
            ),
            "second_half": replay_window(
                bars, start_idx=mid, end_idx=len(bars), params=resolved, market_type=market_type,
                fee_rate=fee, slippage=slip, funding_rate=funding, emit_last_signal=False,
            ),
        }
    passed, reason = evaluate_slice_gates(oos_metrics, baseline_oos, thresholds)
    return {
        "symbol": symbol,
        "market_type": market_type,
        "timeframe": timeframe,
        "passed": passed,
        "reason": reason,
        "failure_reason": reason,
        "candle_count": len(bars),
        "gap_count": gaps,
        "split_idx": split_idx,
        "candles_fingerprint": candles_fingerprint(bars),
        "is": is_metrics,
        "oos": oos_metrics,
        "baseline_oos": baseline_oos,
        "oos_subwindows": oos_subwindows,
        "is_window": is_metrics.get("window"),
        "oos_window": oos_metrics.get("window"),
    }


def default_scope_for_candidate(sample_scope: dict | None) -> tuple[list[str], list[str], str]:
    scope = sample_scope or {}
    symbols = [str(item).upper() for item in (scope.get("symbols") or ["BTCUSDT", "ETHUSDT"])]
    markets = [normalize_market_type(item) for item in (scope.get("market_types") or ["SPOT", "FUTURES"])]
    timeframe = str(scope.get("timeframe") or "1h")
    symbols = [item for item in symbols if item in ALLOWED_SYMBOLS] or ["BTCUSDT", "ETHUSDT"]
    markets = [item for item in markets if item in {"SPOT", "FUTURES"}] or ["SPOT", "FUTURES"]
    if timeframe not in ALLOWED_TIMEFRAMES:
        timeframe = "1h"
    return symbols, markets, timeframe


def run_portfolio_replay(
    session: Session, *, trading_mode: str, symbols: list[str], market_types: list[str], timeframe: str,
    params: dict[str, Any], baseline_params: dict[str, Any], thresholds: dict[str, Any],
    as_of: datetime | None = None, evaluation_scope: str = EVALUATION_SCOPE_PROMPT,
) -> dict[str, Any]:
    slices: list[dict[str, Any]] = []
    fingerprints: list[str] = []
    reasons: list[str] = []
    for symbol in symbols:
        for market in market_types:
            market_type = normalize_market_type(market)
            bars = load_closed_bars(
                session, trading_mode=trading_mode, symbol=symbol, market_type=market_type,
                timeframe=timeframe, as_of=as_of,
            )
            result = replay_slice(
                bars, symbol=symbol, market_type=market_type, timeframe=timeframe,
                params=params, baseline_params=baseline_params, thresholds=thresholds,
            )
            slices.append(result)
            if result.get("candles_fingerprint"):
                fingerprints.append(str(result["candles_fingerprint"]))
            if not result.get("passed"):
                reasons.append(f"{symbol}:{market_type}:{result.get('reason')}")
    passed = bool(slices) and all(bool(item.get("passed")) for item in slices)
    oos_nets = [float(item["oos"]["net_return_pct"]) for item in slices if isinstance(item.get("oos"), dict)]
    oos_dds = [float(item["oos"]["max_drawdown_pct"]) for item in slices if isinstance(item.get("oos"), dict)]
    fingerprint = hashlib.sha256("|".join(fingerprints).encode("utf-8")).hexdigest() if fingerprints else None
    first_ok = next((item for item in slices if item.get("is")), None)
    return {
        "passed": passed,
        "reason": None if passed else (reasons[0].split(":")[-1] if reasons else "replay_failed"),
        "failure_reasons": reasons,
        "validation_mode": "candle_replay",
        "oos_validated": True,
        "evaluation_scope": evaluation_scope,
        "evaluation_scope_note": PROMPT_SCOPE_NOTE,
        "survivorship_note": SURVIVORSHIP_NOTE,
        "evidence_limitations": list(EVIDENCE_LIMITATIONS),
        "symbols": symbols,
        "market_types": market_types,
        "timeframe": timeframe,
        "per_slice_results": slices,
        "is_metrics": first_ok.get("is") if first_ok else None,
        "oos_metrics": first_ok.get("oos") if first_ok else None,
        "baseline_oos_metrics": first_ok.get("baseline_oos") if first_ok else None,
        "is_window": first_ok.get("is_window") if first_ok else None,
        "oos_window": first_ok.get("oos_window") if first_ok else None,
        "oos_net_return_pct": (sum(oos_nets) / len(oos_nets)) if oos_nets else None,
        "oos_max_drawdown_pct": max(oos_dds) if oos_dds else None,
        "candles_fingerprint": fingerprint,
        "params_snapshot": params,
        "baseline_params": baseline_params,
    }
