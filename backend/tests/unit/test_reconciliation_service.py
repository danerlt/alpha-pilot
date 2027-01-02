"""对账引擎离线单测。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.common.exception.errors import BusinessRuleException
from src.common.response.response_code import ErrorCode
from src.core.exchange.types import ExchangeFuturesPosition, ExchangeSpotBalance, OrderResult
from src.models.position import Position
from src.models.reconciliation import ReconciliationRun
from src.services.execution.reconciliation import ReconciliationService
from tests.fakes.fake_exchange import FakeExchangeAdapter


@pytest.fixture
def session(pg_session):
    return pg_session


def _fut(**kw):
    base = dict(symbol="BTCUSDT", position_side="LONG", quantity=0.01, entry_price=50000, mark_price=50000, unrealized_pnl=0, leverage=3, margin_mode="ISOLATED", isolated_margin=100, liquidation_price=40000)
    base.update(kw)
    return ExchangeFuturesPosition(**base)


def test_exchange_only_is_critical(session):
    ad = FakeExchangeAdapter()
    ad.futures_positions = [_fut()]
    run = ReconciliationService(session, ad).run_once(account_id=1, trading_mode="testnet", trigger_source="manual")
    assert run.status == "completed"
    assert run.severity == "CRITICAL"
    assert run.resolved is False


def test_cross_margin_critical(session):
    session.add(Position(account_id=1, trading_mode="testnet", symbol="BTCUSDT", status="open", side="LONG", quantity=0.01, entry_price=50000, stop_loss=49000, opened_at=datetime.now(timezone.utc), market_type="USDM_PERP", position_side="LONG", leverage=3))
    session.flush()
    ad = FakeExchangeAdapter()
    ad.futures_positions = [_fut(margin_mode="CROSS")]
    run = ReconciliationService(session, ad).run_once(account_id=1, trading_mode="testnet", trigger_source="manual")
    assert run.severity == "CRITICAL"


def test_list_open_orders_failure_marks_failed(session):
    ad = FakeExchangeAdapter()
    ad.fail_list_open_orders = True
    run = ReconciliationService(session, ad).run_once(account_id=1, trading_mode="testnet", trigger_source="manual")
    assert run.status == "failed"
    with pytest.raises(BusinessRuleException) as ei:
        ReconciliationService(session, ad).acknowledge(run_id=run.id, account_id=1, trading_mode="testnet", confirmation="CONFIRM RECONCILIATION RESOLVED", reason="retry later", operator_user_id=1)
    assert ei.value.error_code in {ErrorCode.RECONCILIATION_BLOCKED, ErrorCode.NOT_FOUND}


def test_adapter_mode_mismatch(session):
    ad = FakeExchangeAdapter(trading_mode="mainnet")
    with pytest.raises(Exception):
        ReconciliationService(session, ad).run_once(account_id=1, trading_mode="testnet", trigger_source="manual")


def test_cleanup_keeps_critical(session):
    old = datetime.now(timezone.utc) - timedelta(days=20)
    session.add(ReconciliationRun(account_id=1, trading_mode="testnet", trigger_source="scheduler", status="completed", severity="NONE", started_at=old, resolved=True))
    session.add(ReconciliationRun(account_id=1, trading_mode="testnet", trigger_source="scheduler", status="completed", severity="CRITICAL", started_at=old, resolved=False))
    session.flush()
    deleted = ReconciliationService(session, FakeExchangeAdapter()).cleanup_history()
    assert deleted >= 1
    left = session.query(ReconciliationRun).all()
    assert any(r.severity == "CRITICAL" for r in left)
    assert not any(r.severity == "NONE" and r.started_at == old for r in left)


def test_unknown_exchange_order_critical(session):
    ad = FakeExchangeAdapter()
    ad.orders["x1"] = OrderResult(exchange_order_id="x1", symbol="BTCUSDT", side="BUY", order_type="LIMIT", status="NEW", requested_quantity=0.01, filled_quantity=0, client_order_id="manual-1", market_type="SPOT")
    run = ReconciliationService(session, ad).run_once(account_id=1, trading_mode="testnet", trigger_source="manual")
    assert run.severity == "CRITICAL"


def test_spot_balance_uses_total(session):
    ad = FakeExchangeAdapter()
    ad.spot_balances["BTC"] = ExchangeSpotBalance(asset="BTC", free=0.0, locked=0.02, total=0.02)
    run = ReconciliationService(session, ad).run_once(account_id=1, trading_mode="testnet", trigger_source="manual")
    assert run.status == "completed"
    assert run.severity in {"WARNING", "CRITICAL"}
