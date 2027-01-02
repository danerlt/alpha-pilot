"""启动向导离线单测。"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from src.common.exception.errors import BusinessRuleException
from src.common.response.response_code import ErrorCode
from src.core.exchange.types import ExchangeFilters
from src.models.account_entity import RiskProfile
from src.models.symbol_config import SymbolConfig
from src.services.system.onboarding import OnboardingService
from tests.fakes.fake_exchange import FakeExchangeAdapter


@pytest.fixture
def session(pg_session):
    s = pg_session
    if s.query(RiskProfile).filter(RiskProfile.account_id == 1, RiskProfile.active.is_(True)).first() is None:
        s.add(RiskProfile(account_id=1, name="default", version=1, active=True, max_position_size_pct=Decimal("0.20"), max_daily_loss_pct=Decimal("0.03"), max_consecutive_losses=3, max_single_risk_pct=Decimal("0.01")))
    now = datetime.now(timezone.utc)
    for symbol, mt in [("BTCUSDT", "SPOT"), ("ETHUSDT", "SPOT")]:
        s.add(SymbolConfig(account_id=1, symbol=symbol, base_asset=symbol.replace("USDT", ""), quote_asset="USDT", enabled=True, market_type=mt, tick_size=Decimal("0.01"), step_size=Decimal("0.00001"), min_qty=Decimal("0.00001"), min_notional=Decimal("5"), filters_synced_at=now))
    s.flush()
    return s


def _adapter(**kw):
    ad = FakeExchangeAdapter(**kw)
    ad.filters[("BTCUSDT", "SPOT")] = ExchangeFilters(symbol="BTCUSDT", market_type="SPOT", tick_size=0.01, step_size=0.00001, min_qty=0.00001, min_notional=5)
    return ad


def test_self_check_readonly_no_submit(session):
    ad = _adapter()
    out = OnboardingService(session, ad).self_check(account_id=1, trading_mode="testnet")
    assert ad.submit_calls == []
    assert len(out["checks"]) == 6
    assert out["can_complete"] is True


def test_mainnet_withdraw_blocking(session):
    ad = _adapter(trading_mode="mainnet")
    ad.permissions = {"read": True, "trade": True, "withdraw": True, "futures": True}
    out = OnboardingService(session, ad).self_check(account_id=1, trading_mode="mainnet")
    conn = next(c for c in out["checks"] if c["check_key"] == "exchange_connectivity")
    assert conn["level"] == "BLOCKING"


def test_enable_futures_false_blocking_when_perp_enabled(session):
    session.add(SymbolConfig(account_id=1, symbol="BTCUSDT", base_asset="BTC", quote_asset="USDT", enabled=True, market_type="USDM_PERP", tick_size=Decimal("0.01"), step_size=Decimal("0.00001"), min_qty=Decimal("0.00001"), filters_synced_at=datetime.now(timezone.utc)))
    session.flush()
    ad = _adapter()
    ad.permissions = {"read": True, "trade": True, "withdraw": False, "futures": False}
    out = OnboardingService(session, ad).self_check(account_id=1, trading_mode="testnet")
    conn = next(c for c in out["checks"] if c["check_key"] == "exchange_connectivity")
    assert conn["level"] == "BLOCKING"


def test_complete_requires_passphrase(session):
    ad = _adapter()
    svc = OnboardingService(session, ad)
    svc.self_check(account_id=1, trading_mode="testnet")
    with pytest.raises(BusinessRuleException) as ei:
        svc.complete(account_id=1, trading_mode="testnet", confirmation="WRONG", checklist_ack={"ack_trading_mode_verified": True, "ack_hard_limits_reviewed": True, "ack_stop_loss_boundary_understood": True, "ack_manual_recovery_required": True}, ack_mainnet_real_funds=None, enabled_symbols=None, operator_user_id=1)
    assert ei.value.error_code == ErrorCode.ONBOARDING_CONFIRM_REQUIRED


def test_testnet_complete_does_not_complete_mainnet(session):
    ad = _adapter()
    svc = OnboardingService(session, ad)
    svc.self_check(account_id=1, trading_mode="testnet")
    svc.complete(account_id=1, trading_mode="testnet", confirmation="CONFIRM ONBOARDING TESTNET", checklist_ack={"ack_trading_mode_verified": True, "ack_hard_limits_reviewed": True, "ack_stop_loss_boundary_understood": True, "ack_manual_recovery_required": True}, ack_mainnet_real_funds=None, enabled_symbols=None, operator_user_id=1)
    main = svc.summary(account_id=1, trading_mode="mainnet")
    assert main["completed"] is False
    first = svc.get_or_create(account_id=1, trading_mode="testnet")
    completed_at = first.completed_at
    svc.self_check(account_id=1, trading_mode="testnet")
    again = svc.get_or_create(account_id=1, trading_mode="testnet")
    assert again.status == "COMPLETED"
    assert again.completed_at == completed_at
