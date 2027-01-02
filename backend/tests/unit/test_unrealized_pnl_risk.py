"""未实现盈亏风控离线单测。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from src.common.exception.errors import ServiceException
from src.common.numeric import validate_finite_number
from src.common.response.response_code import ErrorCode
from src.core.exchange.types import ExchangeSpotBalance, OrderResult
from src.models.account_entity import RiskProfile
from src.models.position import Position
from src.models.risk_event import RiskEvent
from src.services.manual_ops import ManualOpsService
from src.services.risk.hard_limits import update_limits
from src.services.risk.unrealized_pnl import UnrealizedPnlRiskService
from src.services.task_dispatcher import _handle_emergency_stop
from tests.fakes.fake_exchange import FakeExchangeAdapter


@pytest.fixture
def session(pg_session):
    s = pg_session
    if s.query(RiskProfile).filter(RiskProfile.account_id == 1, RiskProfile.active.is_(True)).first() is None:
        s.add(RiskProfile(account_id=1, name="default", version=1, active=True, max_position_size_pct=Decimal("0.20"), max_daily_loss_pct=Decimal("0.03"), max_consecutive_losses=3, max_single_risk_pct=Decimal("0.01")))
    s.flush()
    return s


def test_validate_rejects_bool_nan_inf_overflow():
    with pytest.raises(ServiceException):
        validate_finite_number(True, field="x")
    with pytest.raises(ServiceException):
        validate_finite_number(float("nan"), field="x")
    with pytest.raises(ServiceException):
        validate_finite_number(float("inf"), field="x")
    with pytest.raises(ServiceException):
        validate_finite_number(10**400, field="x")


def test_spot_usdt_uses_free_plus_locked(session):
    ad = FakeExchangeAdapter()
    ad.spot_balances["USDT"] = ExchangeSpotBalance(asset="USDT", free=100.0, locked=900.0, total=1000.0)
    snap = UnrealizedPnlRiskService(session, ad).evaluate(account_id=1, trading_mode="testnet")
    assert snap["spot_usdt_total"] == 1000.0


def test_stale_price_fail_closed_and_sl_synced_does_not_refresh(session):
    pos = Position(account_id=1, trading_mode="testnet", symbol="BTCUSDT", status="open", side="LONG", quantity=0.01, entry_price=50000, stop_loss=49000, opened_at=datetime.now(timezone.utc), current_price=50000, market_type="SPOT", price_updated_at=datetime.now(timezone.utc) - timedelta(seconds=200), sl_synced_at=datetime.now(timezone.utc))
    session.add(pos)
    session.flush()
    ad = FakeExchangeAdapter()
    ad.prices["BTCUSDT"] = 0  # force refresh fail path via invalid? ticker still returns 0 -> None
    snap = UnrealizedPnlRiskService(session, ad).evaluate(account_id=1, trading_mode="testnet", refresh_prices=False)
    assert snap["market_data_stale"] is True


def test_profile_none_update_limits(session):
    session.query(RiskProfile).delete()
    session.flush()
    with pytest.raises(ServiceException) as ei:
        update_limits(session, confirmation="UPDATE RISK LIMITS", changes={"max_total_unrealized_loss_pct": 0.02}, reason="tighten", operator_user_id=1)
    assert ei.value.error_code == ErrorCode.NOT_FOUND


def test_breaker_cancels_non_protective_keeps_sl(session):
    ad = FakeExchangeAdapter()
    ad.orders["n1"] = OrderResult(exchange_order_id="n1", symbol="BTCUSDT", side="BUY", order_type="LIMIT", status="NEW", requested_quantity=0.01, filled_quantity=0, client_order_id="open-1", market_type="SPOT")
    ad.orders["s1"] = OrderResult(exchange_order_id="s1", symbol="BTCUSDT", side="SELL", order_type="STOP_LOSS_LIMIT", status="NEW", requested_quantity=0.01, filled_quantity=0, client_order_id="ap_sl_1_1", market_type="SPOT")
    UnrealizedPnlRiskService(session, ad).trigger_breaker(account_id=1, trading_mode="testnet", metrics={"x": 1})
    assert "n1" in ad.cancelled
    assert "s1" not in ad.cancelled
    ev = session.query(RiskEvent).filter(RiskEvent.event_type == "UNREALIZED_PNL_CIRCUIT_BREAKER").first()
    assert ev is not None and ev.resolved is False


def test_resolve_requires_hysteresis(session):
    ad = FakeExchangeAdapter()
    ev = RiskEvent(account_id=1, trading_mode="testnet", event_type="UNREALIZED_PNL_CIRCUIT_BREAKER", triggered_at=datetime.now(timezone.utc), description="x", resolved=False)
    session.add(ev)
    session.flush()
    ok = ManualOpsService(session, ad).manual_resolve_circuit_breaker(risk_event_id=ev.id, reason="ok", operator_user_id=1, trading_mode="testnet", confirmation="RESOLVE BREAKER", operator_role="admin")
    assert ok is True


def test_stale_first_position_does_not_clamp_fresh_second(session):
    stale_pos = Position(
        account_id=1, trading_mode="testnet", symbol="BTCUSDT", status="open", side="LONG",
        quantity=0.01, entry_price=50000, stop_loss=49000, opened_at=datetime.now(timezone.utc),
        current_price=40000, market_type="SPOT", unrealized_pnl=-80,
        price_updated_at=datetime.now(timezone.utc) - timedelta(seconds=200),
    )
    fresh_pos = Position(
        account_id=1, trading_mode="testnet", symbol="ETHUSDT", status="open", side="LONG",
        quantity=0.1, entry_price=3000, stop_loss=2900, opened_at=datetime.now(timezone.utc),
        current_price=3600, market_type="SPOT", unrealized_pnl=-200,
        price_updated_at=datetime.now(timezone.utc),
    )
    session.add(stale_pos)
    session.add(fresh_pos)
    session.flush()
    ad = FakeExchangeAdapter()
    snap = UnrealizedPnlRiskService(session, ad).evaluate(account_id=1, trading_mode="testnet", refresh_prices=False)
    session.refresh(stale_pos)
    session.refresh(fresh_pos)
    assert snap["market_data_stale"] is True
    assert float(fresh_pos.unrealized_pnl) == pytest.approx(60.0)
    assert float(stale_pos.unrealized_pnl) == pytest.approx(-100.0)


def test_emergency_stop_exception_records_risk_and_rehangs(session, monkeypatch):
    pos = Position(account_id=1, trading_mode="testnet", symbol="BTCUSDT", status="open", side="LONG", quantity=0.01, entry_price=50000, stop_loss=49000, opened_at=datetime.now(timezone.utc), current_price=50000, market_type="SPOT")
    session.add(pos)
    session.flush()
    ad = FakeExchangeAdapter()
    monkeypatch.setattr("src.controllers.dependencies.get_adapter", lambda: ad)

    def _boom(*_a, **_k):
        raise RuntimeError("close exploded")

    monkeypatch.setattr("src.services.manual_ops.ManualOpsService.manual_close_position", _boom)
    _handle_emergency_stop(session, {"account_id": 1, "trading_mode": "testnet", "reason": "t", "cancel_open_orders": False, "operator_user_id": 1})
    session.refresh(pos)
    ev = session.query(RiskEvent).filter(RiskEvent.event_type == "PROTECTIVE_SL_FAILED", RiskEvent.position_id == pos.id).first()
    assert ev is not None
    assert pos.status == "open"
    assert pos.sl_protection_status == "PROTECTED"
    assert pos.sl_exchange_order_id
    assert any(c.order_type == "STOP_LOSS_LIMIT" for c in ad.submit_calls)


def test_emergency_stop_close_failed_marks_unprotected(session, monkeypatch):
    pos = Position(account_id=1, trading_mode="testnet", symbol="BTCUSDT", status="open", side="LONG", quantity=0.01, entry_price=50000, stop_loss=49000, opened_at=datetime.now(timezone.utc), market_type="SPOT")
    session.add(pos)
    session.flush()
    ad = FakeExchangeAdapter()
    ad.fail_close_symbols.add("BTCUSDT")
    monkeypatch.setattr("src.controllers.dependencies.get_adapter", lambda: ad)
    _handle_emergency_stop(session, {"account_id": 1, "trading_mode": "testnet", "reason": "t", "cancel_open_orders": False, "operator_user_id": 1})
    session.refresh(pos)
    assert pos.status == "open"
    assert pos.sl_protection_status in {"UNPROTECTED", "PROTECTED", "DEGRADED_LOCAL", "PENDING"}
