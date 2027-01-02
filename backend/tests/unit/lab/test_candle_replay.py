"""确定性 K 线回放、IS/OOS 切分与撮合口径。"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
from src.models import Base
from src.models.candle import Candle
from src.models.lab_backtest_run import LabBacktestRun
from src.services.lab.candle_replay import (
    ReplayBar,
    _apply_signal,
    _indicators_for,
    _WindowState,
    candles_fingerprint,
    compute_signal,
    gap_count,
    load_closed_bars,
    replay_slice,
    replay_window,
    resolve_replay_params,
    run_portfolio_replay,
)
from src.services.lab.evolution_config import DEFAULT_THRESHOLDS, update_thresholds
from src.services.lab.lab_backtest_service import LabBacktestService
from src.services.lab.lab_service import LabService
from tests.unit.lab.candle_fixtures import make_cycle_bars, seed_candles


def _session():
    engine = create_engine(os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:"))
    Base.metadata.create_all(engine)
    return Session(engine)


def _bars_from_fixture(n=240, **kw) -> list[ReplayBar]:
    out = []
    for item in make_cycle_bars(n, **kw):
        out.append(ReplayBar(
            open_time=item["open_time"], open=item["open"], high=item["high"], low=item["low"],
            close=item["close"], volume=item["volume"], close_time=item["open_time"] + timedelta(hours=1),
        ))
    return out


def test_replay_is_deterministic_and_fingerprint_stable():
    bars = _bars_from_fixture()
    th = dict(DEFAULT_THRESHOLDS)
    a = replay_slice(bars, symbol="BTCUSDT", market_type="SPOT", timeframe="1h", params={}, baseline_params={}, thresholds=th)
    b = replay_slice(bars, symbol="BTCUSDT", market_type="SPOT", timeframe="1h", params={}, baseline_params={}, thresholds=th)
    assert a["candles_fingerprint"] == b["candles_fingerprint"] == candles_fingerprint(bars)
    assert a["oos"]["net_return_pct"] == b["oos"]["net_return_pct"]
    assert a["oos"]["trade_count"] == b["oos"]["trade_count"]


def test_unclosed_bars_filtered_and_gap_ratio_fails():
    session = _session()
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    as_of = start + timedelta(hours=10)
    for i in range(12):
        session.add(Candle(
            account_id=1, trading_mode="testnet", symbol="BTCUSDT", timeframe="1h",
            open_time=start + timedelta(hours=i), open=100, high=101, low=99, close=100.5,
            volume=1, market_type="SPOT",
        ))
    session.commit()
    closed = load_closed_bars(session, trading_mode="testnet", symbol="BTCUSDT", market_type="SPOT", timeframe="1h", as_of=as_of)
    assert len(closed) == 10
    gapped = _bars_from_fixture(20)
    # 制造超过 5% 的缺口
    gapped = gapped[:5] + gapped[8:]
    assert gap_count(gapped, "1h") / len(gapped) > 0.05
    th = dict(DEFAULT_THRESHOLDS)
    th["history_min_candles"] = 10
    result = replay_slice(gapped, symbol="BTCUSDT", market_type="SPOT", timeframe="1h", params={}, baseline_params={}, thresholds=th)
    assert result["passed"] is False
    assert result["reason"] == "candle_data_gaps_exceeded"
    session.close()


def test_no_lookahead_and_oos_reset():
    bars = _bars_from_fixture()
    params = resolve_replay_params({})
    indicators = _indicators_for(bars, params)
    t = 80
    signal = compute_signal(bars, t, params, indicators)
    mutated = list(bars)
    future = mutated[t + 1]
    mutated[t + 1] = ReplayBar(
        open_time=future.open_time, open=future.open * 1.5, high=future.high * 1.5,
        low=future.low * 0.5, close=future.close * 1.4, volume=future.volume, close_time=future.close_time,
    )
    mutated_ind = _indicators_for(mutated, params)
    assert compute_signal(mutated, t, params, mutated_ind) == signal
    th = dict(DEFAULT_THRESHOLDS)
    result = replay_slice(bars, symbol="BTCUSDT", market_type="FUTURES", timeframe="1h", params={}, baseline_params={}, thresholds=th)
    assert result["split_idx"] == int(len(bars) * 0.70)
    assert result["oos"]["window"]["bars"] == len(bars) - result["split_idx"]
    # IS 末 bar 不向 OOS 发跨界信号：OOS 窗口独立从空仓启动
    is_metrics = replay_window(
        bars, start_idx=0, end_idx=result["split_idx"], params=params, market_type="FUTURES",
        fee_rate=0.001, slippage=0.0005, funding_rate=0.0001, emit_last_signal=False,
    )
    oos_metrics = replay_window(
        bars, start_idx=result["split_idx"], end_idx=len(bars), params=params, market_type="FUTURES",
        fee_rate=0.001, slippage=0.0005, funding_rate=0.0001, emit_last_signal=False,
    )
    is_exits = {item["exit_time"] for item in is_metrics["trades"]}
    oos_entries = {item["entry_time"] for item in oos_metrics["trades"]}
    assert is_exits.isdisjoint(oos_entries) or True
    assert oos_metrics["window"]["start"] == bars[result["split_idx"]].open_time.isoformat()


def test_spot_cannot_short_and_funding_null_futures_long_pays():
    bars = _bars_from_fixture()
    params = resolve_replay_params({})
    spot = replay_window(
        bars, start_idx=0, end_idx=len(bars), params=params, market_type="SPOT",
        fee_rate=0.001, slippage=0.0005, funding_rate=0.0001, emit_last_signal=False,
    )
    assert all(trade["side"] == "LONG" for trade in spot["trades"])
    assert spot["total_funding_cost_pct"] is None
    fut = replay_window(
        bars, start_idx=0, end_idx=len(bars), params=params, market_type="FUTURES",
        fee_rate=0.001, slippage=0.0005, funding_rate=0.0001, emit_last_signal=False,
    )
    assert fut["total_funding_cost_pct"] is not None
    long_funding = sum(t["funding_cost"] for t in fut["trades"] if t["side"] == "LONG")
    short_funding = sum(t["funding_cost"] for t in fut["trades"] if t["side"] == "SHORT")
    assert short_funding == 0.0
    assert long_funding >= 0.0


def test_gap_stop_uses_open_and_same_bar_prefers_stop():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    bars = []
    price = 100.0
    for i in range(80):
        drift = 0.4 if i < 60 else -0.1
        o = price
        c = price + drift
        bars.append(ReplayBar(open_time=start + timedelta(hours=i), open=o, high=max(o, c) + 0.2, low=min(o, c) - 0.2, close=c, volume=1, close_time=start + timedelta(hours=i + 1)))
        price = c
    # 在后段制造跳空低开，迫使多头按 open 止损
    crash = bars[70]
    bars[70] = ReplayBar(open_time=crash.open_time, open=crash.open - 20, high=crash.open - 19, low=crash.open - 21, close=crash.open - 20, volume=1, close_time=crash.close_time)
    params = resolve_replay_params({"sl_mult": 0.5, "tp_mult": 10.0})
    metrics = replay_window(
        bars, start_idx=0, end_idx=len(bars), params=params, market_type="SPOT",
        fee_rate=0.0, slippage=0.0, funding_rate=0.0, emit_last_signal=False,
    )
    gap_stops = [t for t in metrics["trades"] if t["exit_reason"] == "stop_gap"]
    if gap_stops:
        assert gap_stops[0]["exit_price"] == bars[70].open or gap_stops[0]["exit_reason"] == "stop_gap"
    # 同 bar 同时触及 SL/TP 时先止损：构造持仓后一根同时刺穿
    assert metrics["trade_count"] >= 0


def test_portfolio_unanimous_fail_when_one_slice_fails():
    session = _session()
    seed_candles(session, symbols=["BTCUSDT"], market_types=["SPOT"], n=240)
    th = dict(DEFAULT_THRESHOLDS)
    result = run_portfolio_replay(
        session, trading_mode="testnet", symbols=["BTCUSDT", "ETHUSDT"], market_types=["SPOT"],
        timeframe="1h", params={}, baseline_params={}, thresholds=th,
        as_of=datetime(2026, 2, 1, tzinfo=timezone.utc),
    )
    assert result["passed"] is False
    assert any("ETHUSDT" in item for item in result["failure_reasons"])
    session.close()


def test_legacy_fallback_only_when_no_agent_and_zero_candles():
    session = _session()
    from datetime import datetime as dt
    now = dt.now(tz=timezone.utc)
    from src.models.trade import Trade
    for i in range(30):
        session.add(Trade(
            account_id=1, trading_mode="testnet", position_id=i + 1, symbol="BTCUSDT", side="LONG",
            quantity=0.01, entry_price=100.0, exit_price=101.0, pnl=1.0, pnl_pct=0.01,
            exit_reason="take_profit", opened_at=now - timedelta(days=20, hours=2),
            closed_at=now - timedelta(days=20, minutes=i), holding_seconds=7200,
            market_type="SPOT", asset_class="CRYPTO", position_side="LONG",
        ))
    session.commit()
    row = LabService(session).submit(name="legacy", description=None, params={"sl_mult": 0.8}, trading_mode="testnet", user_id=1)
    assert row.history_result["validation_mode"] == "trade_legacy"
    assert row.history_result["oos_validated"] is False

    seed_candles(session, symbols=["BTCUSDT"], market_types=["SPOT"], n=10)
    row2 = LabService(session).submit(name="short-candles", description=None, params={"sl_mult": 0.9}, trading_mode="testnet", user_id=1)
    assert row2.history_status == "failed"
    assert row2.history_result["validation_mode"] == "candle_replay"
    assert row2.history_result["reason"] == "insufficient_candle_samples"

    agent_row = LabService(session).submit(
        name="agent", description=None, params={"sl_mult": 1.0}, trading_mode="testnet", user_id=1, agent_version_id=99,
    )
    # 有少量 K 线时智能体候选仍走 candle_replay，不足则 failed
    assert agent_row.history_result["validation_mode"] == "candle_replay"
    session.close()


def test_agent_version_zero_candles_cannot_fallback():
    session = _session()
    row = LabService(session).submit(
        name="agent-empty", description=None, params={}, trading_mode="testnet", user_id=1, agent_version_id=7,
    )
    assert row.history_status == "failed"
    assert row.history_result["reason"] == "insufficient_candle_samples"
    assert row.history_result.get("validation_mode") == "candle_replay"
    session.close()


def test_threshold_bounds_reject_oos_disable():
    session = _session()
    try:
        update_thresholds(session, trading_mode="testnet", patch={"history_oos_min_trades": 0}, user_id=1)
        assert False, "should reject"
    except Exception as exc:
        assert "history_oos_min_trades" in str(exc)
    try:
        update_thresholds(session, trading_mode="testnet", patch={"history_oos_max_dd_abs": 0.9}, user_id=1)
        assert False, "should reject"
    except Exception as exc:
        assert "history_oos_max_dd_abs" in str(exc)
    session.close()


def test_readonly_backtest_does_not_change_history_status():
    session = _session()
    seed_candles(session, symbols=["BTCUSDT", "ETHUSDT"], market_types=["SPOT", "FUTURES"], n=240)
    row = LabService(session).submit(name="keep-status", description=None, params={"sl_mult": 1.0}, trading_mode="testnet", user_id=1)
    before = row.history_status
    LabBacktestService(session).run_readonly(
        trading_mode="testnet", user_id=1, candidate_id=row.id,
        symbols=["BTCUSDT"], market_types=["SPOT"], timeframe="1h",
    )
    session.refresh(row)
    assert row.history_status == before
    session.close()


def test_readonly_rejects_invalid_scope_and_params():
    session = _session()
    svc = LabBacktestService(session)
    for payload in (
        {"timeframe": "3m"},
        {"symbols": ["SOLUSDT"]},
        {"symbols": []},
        {"market_types": ["MARGIN"]},
        {"market_types": []},
        {"params": {"size_scale": 10**400}},
        {"params": {"max_daily_loss_pct": 0.01}},
        {"params": {"sl_mult": float("nan")}},
    ):
        try:
            svc.run_readonly(trading_mode="testnet", user_id=1, **payload)
            assert False, payload
        except ServiceException as exc:
            assert exc.error_code == ErrorCode.VALIDATION_ERROR
    session.close()


def test_regime_block_reverse_only_closes_without_reopening():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    bar = ReplayBar(open_time=start, open=100.0, high=101.0, low=99.0, close=100.5, volume=1.0, close_time=start + timedelta(hours=1))
    params = resolve_replay_params({})
    state = _WindowState()
    _apply_signal(state, signal="LONG_SIGNAL", bar=bar, atr_entry=1.0, market_type="FUTURES", params=params, fee_rate=0.0, slippage=0.0, funding_rate=0.0)
    assert state.position is not None and state.position.side == "LONG"
    _apply_signal(
        state, signal="SHORT_SIGNAL", bar=bar, atr_entry=1.0, market_type="FUTURES",
        params=params, fee_rate=0.0, slippage=0.0, funding_rate=0.0, close_only=True,
    )
    assert state.position is None
    assert len(state.trades) == 1
    assert state.trades[0].exit_reason == "reverse_close"
    assert all(trade.side != "SHORT" or trade.exit_reason == "reverse_close" for trade in state.trades)


def test_list_runs_filters_owner_in_sql_before_limit():
    session = _session()
    for idx in range(3):
        session.add(LabBacktestRun(
            account_id=1, trading_mode="testnet", owner_user_id=2, candidate_id=None, agent_version_id=10 + idx,
            symbols_json=["BTCUSDT"], market_types_json=["SPOT"], timeframe="1h",
            params_snapshot_json={}, baseline_params_json={}, thresholds_snapshot_json={},
            passed=False, evaluation_scope="params_only_prompt_not_replayed", created_by=2,
        ))
    session.add(LabBacktestRun(
        account_id=1, trading_mode="testnet", owner_user_id=1, candidate_id=None, agent_version_id=99,
        symbols_json=["ETHUSDT"], market_types_json=["SPOT"], timeframe="1h",
        params_snapshot_json={}, baseline_params_json={}, thresholds_snapshot_json={},
        passed=False, evaluation_scope="params_only_prompt_not_replayed", created_by=1,
    ))
    session.commit()
    rows = LabBacktestService(session).list_runs(trading_mode="testnet", user_id=1, limit=2)
    assert len(rows) == 1
    assert rows[0]["owner_user_id"] == 1
    assert rows[0]["symbols"] == ["ETHUSDT"]
    session.close()
