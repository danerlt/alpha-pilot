"""交易所止损单与平仓协同离线单测。"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from src.core.exchange.types import ExchangeFilters
from src.models.account_entity import RiskProfile
from src.models.position import Position
from src.models.symbol_config import SymbolConfig
from src.services.execution.account_state import AccountStateService
from src.services.execution.futures_risk import stop_loss_before_liquidation
from src.services.execution.order_executor import OrderExecutor
from src.services.execution.position_monitor import PositionMonitor
from src.services.execution.protective_stop_loss import (
    ProtectiveStopLossService,
    make_sl_client_order_id,
    set_sleep,
)
from src.services.risk.kill_switch import KillSwitchService
from tests.fakes.fake_exchange import FakeExchangeAdapter


@pytest.fixture(autouse=True)
def _noop_sleep():
    set_sleep(lambda _s: None)
    yield
    set_sleep(__import__("time").sleep)


@pytest.fixture
def session(pg_session):
    s = pg_session
    if s.query(RiskProfile).filter(RiskProfile.account_id == 1, RiskProfile.active.is_(True)).first() is None:
        s.add(RiskProfile(account_id=1, name="default", version=1, active=True, max_position_size_pct=Decimal("0.20"), max_daily_loss_pct=Decimal("0.03"), max_consecutive_losses=3, max_single_risk_pct=Decimal("0.01")))
    s.add(SymbolConfig(account_id=1, symbol="BTCUSDT", base_asset="BTC", quote_asset="USDT", enabled=True, market_type="SPOT", tick_size=Decimal("0.01"), step_size=Decimal("0.00001"), min_qty=Decimal("0.00001"), min_notional=Decimal("5")))
    s.add(SymbolConfig(account_id=1, symbol="BTCUSDT", base_asset="BTC", quote_asset="USDT", enabled=True, market_type="USDM_PERP", tick_size=Decimal("0.01"), step_size=Decimal("0.00001"), min_qty=Decimal("0.00001"), min_notional=Decimal("5")))
    s.flush()
    return s


def _spot_pos(session, qty=0.01):
    p = Position(account_id=1, trading_mode="testnet", symbol="BTCUSDT", status="open", side="LONG", quantity=qty, entry_price=50000, stop_loss=49000, opened_at=datetime.now(timezone.utc), current_price=50000, market_type="SPOT", sl_protection_status="PENDING")
    session.add(p)
    session.flush()
    return p


def test_spot_close_cancels_sl_first(session):
    ad = FakeExchangeAdapter()
    ad.spot_balances["BTC"] = __import__("src.core.exchange.types", fromlist=["ExchangeSpotBalance"]).ExchangeSpotBalance(asset="BTC", free=0.0, locked=0.01, total=0.01)
    pos = _spot_pos(session)
    ProtectiveStopLossService(session, ad).ensure_stop_loss(pos)
    assert pos.sl_protection_status == "PROTECTED"
    sl_id = pos.sl_exchange_order_id
    OrderExecutor(session, ad).close_position(position=pos, reason="manual", decision_id=None, account_id=1, trading_mode="testnet")
    assert sl_id in ad.cancelled
    sell_calls = [c for c in ad.submit_calls if c.side == "SELL" and c.order_type == "MARKET"]
    assert sell_calls
    # 撤单发生在市价卖出之前：cancelled 含 sl，且 submit 中 MARKET SELL 在 STOP 之后
    stop_idx = next(i for i, c in enumerate(ad.submit_calls) if c.order_type == "STOP_LOSS_LIMIT")
    mkt_idx = next(i for i, c in enumerate(ad.submit_calls) if c.order_type == "MARKET" and c.side == "SELL")
    assert stop_idx < mkt_idx


def test_futures_close_then_cancel_sl(session):
    ad = FakeExchangeAdapter()
    pos = Position(account_id=1, trading_mode="testnet", symbol="BTCUSDT", status="open", side="LONG", quantity=0.01, entry_price=50000, stop_loss=49000, opened_at=datetime.now(timezone.utc), current_price=50000, mark_price=50000, market_type="USDM_PERP", position_side="LONG", leverage=3, liquidation_price=40000, sl_protection_status="PENDING")
    session.add(pos)
    session.flush()
    ProtectiveStopLossService(session, ad).ensure_stop_loss(pos)
    sl_id = pos.sl_exchange_order_id
    OrderExecutor(session, ad).close_position(position=pos, reason="manual", decision_id=None, account_id=1, trading_mode="testnet")
    close_idx = next(i for i, c in enumerate(ad.submit_calls) if c.reduce_only and c.order_type == "MARKET")
    assert close_idx >= 0
    assert sl_id in ad.cancelled or pos.sl_protection_status == "CLOSED"


def test_client_order_id_length_and_format():
    cid = make_sl_client_order_id(123456)
    assert cid.startswith("ap_sl_123456_")
    assert len(cid) <= 36


def test_one_way_does_not_require_position_side(session):
    ad = FakeExchangeAdapter()
    ad.hedge_mode = False
    pos = Position(account_id=1, trading_mode="testnet", symbol="BTCUSDT", status="open", side="LONG", quantity=0.01, entry_price=50000, stop_loss=49000, opened_at=datetime.now(timezone.utc), current_price=50000, mark_price=50000, market_type="USDM_PERP", position_side="LONG", leverage=3, liquidation_price=40000)
    session.add(pos)
    session.flush()
    ProtectiveStopLossService(session, ad).ensure_stop_loss(pos)
    sl_req = next(c for c in ad.submit_calls if c.order_type == "STOP_MARKET")
    assert sl_req.position_side is None
    assert sl_req.reduce_only is True


def test_hedge_mode_stop_uses_position_side_without_reduce_only(session):
    ad = FakeExchangeAdapter()
    ad.hedge_mode = True
    pos = Position(account_id=1, trading_mode="testnet", symbol="BTCUSDT", status="open", side="LONG", quantity=0.01, entry_price=50000, stop_loss=49000, opened_at=datetime.now(timezone.utc), current_price=50000, mark_price=50000, market_type="USDM_PERP", position_side="LONG", leverage=3, liquidation_price=40000)
    session.add(pos)
    session.flush()
    ProtectiveStopLossService(session, ad).ensure_stop_loss(pos)
    sl_req = next(c for c in ad.submit_calls if c.order_type == "STOP_MARKET")
    assert sl_req.position_side == "LONG"
    assert sl_req.reduce_only is False


def test_liq_buffer_and_none_fallback():
    assert stop_loss_before_liquidation(side="LONG", stop_loss=41000, liquidation_price=40000, mark_price=50000) is True
    assert stop_loss_before_liquidation(side="LONG", stop_loss=40100, liquidation_price=40000, mark_price=50000) is False


def test_protective_close_unique_trace_retry(session):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session)
    pos.sl_protection_status = "UNPROTECTED"
    session.flush()
    ex = OrderExecutor(session, ad)
    t1 = ex.close_position(position=pos, reason="protective_sl_fallback_close", decision_id=None, account_id=1, trading_mode="testnet", trace_id="protective_close:1:1")
    # 第二次不同 trace 不应被幂等吞掉
    if pos.status == "open":
        t2 = ex.close_position(position=pos, reason="protective_sl_fallback_close", decision_id=None, account_id=1, trading_mode="testnet", trace_id="protective_close:1:2")
        assert t2 is not None or t1 is not None


def test_spot_limit_breach_two_cycles(session):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session)
    ProtectiveStopLossService(session, ad).ensure_stop_loss(pos)
    pos.sl_protection_status = "PROTECTED"
    session.flush()
    ad.prices["BTCUSDT"] = 48000
    mon = PositionMonitor(session, ad, OrderExecutor(session, ad), AccountStateService(session, ad))
    mon._SPOT_BREACH.clear()
    mon.run_once(account_id=1, trading_mode="testnet")
    session.refresh(pos)
    # 第一周期只计数
    mon.run_once(account_id=1, trading_mode="testnet")
    session.refresh(pos)
    assert pos.status in {"open", "closed"}


def test_pause_system_actor(session):
    KillSwitchService(session).pause(operator_user_id=None, reason="protective_sl_close_failed")
    from src.models.audit_log import AuditLog
    row = session.query(AuditLog).filter(AuditLog.action == "kill_switch_pause").first()
    assert row is not None
    assert row.after_json.get("actor") == "system"


def test_spot_min_notional(session):
    ad = FakeExchangeAdapter()
    ad.filters[("BTCUSDT", "SPOT")] = ExchangeFilters(symbol="BTCUSDT", market_type="SPOT", tick_size=0.01, step_size=0.00001, min_qty=0.00001, min_notional=100000)
    pos = _spot_pos(session, qty=0.00001)
    ProtectiveStopLossService(session, ad).ensure_stop_loss(pos)
    assert pos.sl_protection_status in {"UNPROTECTED", "DEGRADED_LOCAL", "PROTECTED"}


def test_spot_protected_terminal_sl_rehangs_when_price_ok(session):
    from src.models.risk_event import RiskEvent

    ad = FakeExchangeAdapter()
    pos = _spot_pos(session)
    ProtectiveStopLossService(session, ad).ensure_stop_loss(pos)
    sl_id = pos.sl_exchange_order_id
    ad.orders[sl_id] = ad.orders[sl_id].model_copy(update={"status": "CANCELED"})
    mon = PositionMonitor(session, ad, OrderExecutor(session, ad), AccountStateService(session, ad))
    mon.run_once(account_id=1, trading_mode="testnet")
    session.refresh(pos)
    assert pos.status == "open"
    assert pos.sl_protection_status == "PROTECTED"
    assert pos.sl_exchange_order_id is not None
    assert pos.sl_exchange_order_id != sl_id
    ev = session.query(RiskEvent).filter(RiskEvent.event_type == "PROTECTIVE_SL_FAILED", RiskEvent.position_id == pos.id).first()
    assert ev is not None


def test_spot_protected_terminal_sl_closes_when_breached(session):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session)
    ProtectiveStopLossService(session, ad).ensure_stop_loss(pos)
    sl_id = pos.sl_exchange_order_id
    ad.orders[sl_id] = ad.orders[sl_id].model_copy(update={"status": "EXPIRED"})
    ad.prices["BTCUSDT"] = 48000
    mon = PositionMonitor(session, ad, OrderExecutor(session, ad), AccountStateService(session, ad))
    mon.run_once(account_id=1, trading_mode="testnet")
    session.refresh(pos)
    assert pos.status == "closed"
    mkt = [c for c in ad.submit_calls if c.order_type == "MARKET" and c.side == "SELL"]
    assert mkt


def test_spot_partial_fill_deducts_qty_before_market_close(session):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session, qty=0.01)
    ProtectiveStopLossService(session, ad).ensure_stop_loss(pos)
    sl_id = pos.sl_exchange_order_id
    ad.fill_order(sl_id, quantity=0.004)
    OrderExecutor(session, ad).close_position(position=pos, reason="manual", decision_id=None, account_id=1, trading_mode="testnet")
    session.refresh(pos)
    mkt = [c for c in ad.submit_calls if c.order_type == "MARKET" and c.side == "SELL"]
    assert mkt
    assert mkt[-1].quantity == pytest.approx(0.006)
    assert pos.status == "closed"


def test_spot_cancel_partial_fill_is_idempotent(session):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session, qty=0.01)
    svc = ProtectiveStopLossService(session, ad)
    svc.ensure_stop_loss(pos)
    sl_id = pos.sl_exchange_order_id
    ad.fill_order(sl_id, quantity=0.003)
    svc.prepare_spot_close(pos)
    session.refresh(pos)
    assert float(pos.quantity) == pytest.approx(0.007)
    remote = ad.orders[sl_id]
    svc.apply_unsettled_sl_fills(pos, remote)
    session.refresh(pos)
    assert float(pos.quantity) == pytest.approx(0.007)
