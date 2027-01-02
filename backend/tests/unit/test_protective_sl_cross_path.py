"""保护性止损跨路径成交结算回归：订单同步 / 对账 / 撤单不得漏扣本地仓位。"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from src.core.exchange.types import ExchangeFuturesPosition, ExchangeSpotBalance
from src.models.account_entity import RiskProfile
from src.models.order import Order
from src.models.position import Position
from src.models.symbol_config import SymbolConfig
from src.models.trade import Trade
from src.services.execution.account_state import AccountStateService
from src.services.execution.order_cancel import OrderCancelService
from src.services.execution.order_executor import OrderExecutor
from src.services.execution.position_monitor import PositionMonitor
from src.services.execution.protective_stop_loss import ProtectiveStopLossService, set_sleep
from src.services.execution.reconciliation import ReconciliationService
from src.services.task_dispatcher import _handle_emergency_stop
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
    if s.query(SymbolConfig).filter(SymbolConfig.symbol == "BTCUSDT", SymbolConfig.market_type == "SPOT").first() is None:
        s.add(SymbolConfig(account_id=1, symbol="BTCUSDT", base_asset="BTC", quote_asset="USDT", enabled=True, market_type="SPOT", tick_size=Decimal("0.01"), step_size=Decimal("0.00001"), min_qty=Decimal("0.00001"), min_notional=Decimal("5")))
    if s.query(SymbolConfig).filter(SymbolConfig.symbol == "BTCUSDT", SymbolConfig.market_type == "USDM_PERP").first() is None:
        s.add(SymbolConfig(account_id=1, symbol="BTCUSDT", base_asset="BTC", quote_asset="USDT", enabled=True, market_type="USDM_PERP", tick_size=Decimal("0.01"), step_size=Decimal("0.00001"), min_qty=Decimal("0.00001"), min_notional=Decimal("5")))
    s.flush()
    return s


def _spot_pos(session, qty=0.01):
    p = Position(account_id=1, trading_mode="testnet", symbol="BTCUSDT", status="open", side="LONG", quantity=qty, entry_price=50000, stop_loss=49000, opened_at=datetime.now(timezone.utc), current_price=50000, market_type="SPOT", sl_protection_status="PENDING")
    session.add(p)
    session.flush()
    return p


def _fut_pos(session, qty=0.01):
    p = Position(account_id=1, trading_mode="testnet", symbol="BTCUSDT", status="open", side="LONG", quantity=qty, entry_price=50000, stop_loss=49000, opened_at=datetime.now(timezone.utc), current_price=50000, mark_price=50000, market_type="USDM_PERP", position_side="LONG", leverage=3, liquidation_price=40000, sl_protection_status="PENDING")
    session.add(p)
    session.flush()
    return p


def _place_spot_sl(session, ad, pos):
    ProtectiveStopLossService(session, ad).ensure_stop_loss(pos)
    assert pos.sl_exchange_order_id
    return pos.sl_exchange_order_id


def _place_hedge_fut_sl(session, ad, pos):
    ad.hedge_mode = True
    ad.futures_positions = [ExchangeFuturesPosition(symbol="BTCUSDT", position_side="LONG", quantity=float(pos.quantity), entry_price=50000, mark_price=50000, unrealized_pnl=0, leverage=3, margin_mode="ISOLATED", isolated_margin=100, liquidation_price=40000)]
    ProtectiveStopLossService(session, ad).ensure_stop_loss(pos)
    sl_req = next(c for c in ad.submit_calls if c.order_type == "STOP_MARKET")
    assert sl_req.reduce_only is False
    assert sl_req.position_side == "LONG"
    return pos.sl_exchange_order_id


def test_a1_spot_partial_fill_then_order_sync_deducts_qty(session):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session)
    sl_id = _place_spot_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.004)
    OrderExecutor(session, ad).reconcile_open_orders(trading_mode="testnet", account_id=1)
    session.refresh(pos)
    assert float(pos.quantity) == pytest.approx(0.006)
    assert pos.status == "open"


def test_a2_spot_full_fill_then_order_sync_closes_position(session):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session)
    sl_id = _place_spot_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.01)
    OrderExecutor(session, ad).reconcile_open_orders(trading_mode="testnet", account_id=1)
    session.refresh(pos)
    assert pos.status == "closed"
    assert pos.sl_protection_status == "CLOSED"
    assert pos.sl_order_id is None
    assert pos.sl_exchange_order_id is None
    trade = session.query(Trade).filter(Trade.position_id == pos.id).first()
    assert trade is not None
    assert float(trade.quantity) == pytest.approx(0.01)


def test_a3_spot_partial_then_exchange_cancel_sync_and_monitor_close_remaining(session):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session)
    sl_id = _place_spot_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.004)
    ad.orders[sl_id] = ad.orders[sl_id].model_copy(update={"status": "CANCELED"})
    OrderExecutor(session, ad).reconcile_open_orders(trading_mode="testnet", account_id=1)
    session.refresh(pos)
    assert float(pos.quantity) == pytest.approx(0.006)
    ad.prices["BTCUSDT"] = 48000
    mon = PositionMonitor(session, ad, OrderExecutor(session, ad), AccountStateService(session, ad))
    mon.run_once(account_id=1, trading_mode="testnet")
    session.refresh(pos)
    mkt = [c for c in ad.submit_calls if c.order_type == "MARKET" and c.side == "SELL"]
    assert mkt
    assert mkt[-1].quantity == pytest.approx(0.006)
    assert pos.status == "closed"


def test_a4_hedge_perp_full_fill_then_order_sync_closes_position(session):
    ad = FakeExchangeAdapter()
    pos = _fut_pos(session)
    sl_id = _place_hedge_fut_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.01)
    OrderExecutor(session, ad).reconcile_open_orders(trading_mode="testnet", account_id=1)
    session.refresh(pos)
    local = session.get(Order, pos.sl_order_id) if pos.sl_order_id else None
    assert pos.status == "closed"
    assert pos.sl_order_id is None
    assert pos.sl_exchange_order_id is None
    trade = session.query(Trade).filter(Trade.position_id == pos.id).first()
    assert trade is not None
    assert local is None or local.intent == "PROTECTIVE_SL"


def test_hedge_perp_partial_fill_then_order_sync_deducts_qty(session):
    ad = FakeExchangeAdapter()
    pos = _fut_pos(session)
    sl_id = _place_hedge_fut_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.004)
    OrderExecutor(session, ad).reconcile_open_orders(trading_mode="testnet", account_id=1)
    session.refresh(pos)
    assert float(pos.quantity) == pytest.approx(0.006)
    assert pos.status == "open"


def test_b_recon_partial_fill_then_close_uses_remaining_qty(session):
    ad = FakeExchangeAdapter()
    ad.spot_balances["BTC"] = ExchangeSpotBalance(asset="BTC", free=0.0, locked=0.01, total=0.01)
    pos = _spot_pos(session)
    sl_id = _place_spot_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.004)
    ReconciliationService(session, ad).run_once(account_id=1, trading_mode="testnet", trigger_source="scheduler")
    session.refresh(pos)
    assert float(pos.quantity) == pytest.approx(0.006)
    OrderExecutor(session, ad).close_position(position=pos, reason="manual", decision_id=None, account_id=1, trading_mode="testnet")
    mkt = [c for c in ad.submit_calls if c.order_type == "MARKET" and c.side == "SELL"]
    assert mkt
    assert mkt[-1].quantity == pytest.approx(0.006)


def test_b_hedge_perp_recon_partial_fill_then_close_remaining(session):
    ad = FakeExchangeAdapter()
    pos = _fut_pos(session)
    sl_id = _place_hedge_fut_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.004)
    ReconciliationService(session, ad).run_once(account_id=1, trading_mode="testnet", trigger_source="scheduler")
    session.refresh(pos)
    assert float(pos.quantity) == pytest.approx(0.006)
    OrderExecutor(session, ad).close_position(position=pos, reason="manual", decision_id=None, account_id=1, trading_mode="testnet")
    mkt = [c for c in ad.submit_calls if c.order_type == "MARKET" and c.side == "SELL"]
    assert mkt
    assert mkt[-1].quantity == pytest.approx(0.006)


def test_c_manual_cancel_partial_fill_then_close_remaining(session):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session)
    sl_id = _place_spot_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.004)
    OrderCancelService(session, ad).cancel(order_id=pos.sl_order_id, trading_mode="testnet", operator_user_id=1, confirmation="CANCEL ORDER", reason="manual")
    session.refresh(pos)
    assert float(pos.quantity) == pytest.approx(0.006)
    OrderExecutor(session, ad).close_position(position=pos, reason="manual", decision_id=None, account_id=1, trading_mode="testnet")
    mkt = [c for c in ad.submit_calls if c.order_type == "MARKET" and c.side == "SELL"]
    assert mkt
    assert mkt[-1].quantity == pytest.approx(0.006)


def test_c_emergency_cancel_all_partial_fill_then_close_remaining(session, monkeypatch):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session)
    sl_id = _place_spot_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.004)
    monkeypatch.setattr("src.controllers.dependencies.get_adapter", lambda: ad)
    _handle_emergency_stop(session, {"account_id": 1, "trading_mode": "testnet", "reason": "t", "cancel_open_orders": True, "operator_user_id": 1})
    session.refresh(pos)
    mkt = [c for c in ad.submit_calls if c.order_type == "MARKET" and c.side == "SELL"]
    assert mkt
    assert mkt[-1].quantity == pytest.approx(0.006)


def test_c_hedge_perp_manual_cancel_partial_then_close_remaining(session):
    ad = FakeExchangeAdapter()
    pos = _fut_pos(session)
    sl_id = _place_hedge_fut_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.004)
    OrderCancelService(session, ad).cancel(order_id=pos.sl_order_id, trading_mode="testnet", operator_user_id=1, confirmation="CANCEL ORDER", reason="manual")
    session.refresh(pos)
    assert float(pos.quantity) == pytest.approx(0.006)
    OrderExecutor(session, ad).close_position(position=pos, reason="manual", decision_id=None, account_id=1, trading_mode="testnet")
    mkt = [c for c in ad.submit_calls if c.order_type == "MARKET"]
    assert mkt
    assert mkt[-1].quantity == pytest.approx(0.006)


def test_repeat_sync_and_apply_are_idempotent(session):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session)
    sl_id = _place_spot_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.004)
    ex = OrderExecutor(session, ad)
    ex.reconcile_open_orders(trading_mode="testnet", account_id=1)
    session.refresh(pos)
    qty_after_first = float(pos.quantity)
    ex.reconcile_open_orders(trading_mode="testnet", account_id=1)
    remote = ad.get_order(pos.symbol, sl_id, market_type="SPOT")
    ProtectiveStopLossService(session, ad).apply_unsettled_sl_fills(pos, remote)
    ProtectiveStopLossService(session, ad).apply_unsettled_sl_fills(pos, remote)
    session.refresh(pos)
    assert qty_after_first == pytest.approx(0.006)
    assert float(pos.quantity) == pytest.approx(0.006)
    trades = session.query(Trade).filter(Trade.position_id == pos.id).all()
    assert len(trades) == 1


def test_spot_remaining_below_min_notional_closes_as_dust(session):
    ad = FakeExchangeAdapter()
    pos = _spot_pos(session, qty=0.01)
    sl_id = _place_spot_sl(session, ad, pos)
    ad.fill_order(sl_id, quantity=0.00996)
    OrderExecutor(session, ad).reconcile_open_orders(trading_mode="testnet", account_id=1)
    session.refresh(pos)
    assert pos.status == "closed"
    assert pos.sl_order_id is None
    assert pos.sl_exchange_order_id is None
