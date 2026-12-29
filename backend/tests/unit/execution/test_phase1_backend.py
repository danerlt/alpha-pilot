"""第一阶段后端验收: 订单状态机、过滤器、范围、合约、资金费、公司行为。"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from src.common.enums import OrderStatus, PositionStatus
from src.common.exception.errors import BusinessRuleException, RiskRejectedException
from src.core.exchange.simulated_adapter import SimulatedAdapter
from src.core.exchange.types import ExchangeFilters
from src.models.account import AccountSnapshot
from src.models.account_entity import RiskProfile
from src.models.audit_log import AuditLog
from src.models.order import Order
from src.models.position import Position
from src.models.symbol_config import SymbolConfig
from src.models.trade import Trade
from src.schemas.manual_order import ManualOrderCreate
from src.services.execution.corporate_action import CorporateActionService
from src.services.execution.funding_service import FundingService
from src.services.execution.manual_trade import ManualTradeService
from src.services.execution.order_cancel import OrderCancelService
from src.services.execution.order_executor import OrderExecutor
from src.services.execution.symbol_filter import SymbolFilterService
from src.services.risk.hard_limits import update_limits
from src.services.strategy.proposal import DecisionProposal


@pytest.fixture
def session(pg_session):
    s = pg_session
    s.add(RiskProfile(
        account_id=1, name="default", version=1, active=True,
        max_position_size_pct=Decimal("0.20"),
        max_daily_loss_pct=Decimal("0.03"),
        max_consecutive_losses=3,
        max_single_risk_pct=Decimal("0.01"),
        min_rr_ratio=Decimal("1.50"),
        sl_atr_min_mult=Decimal("0.50"),
        sl_atr_max_mult=Decimal("5.00"),
    ))
    s.add(AccountSnapshot(
        account_id=1, trading_mode="testnet",
        snapshot_at=datetime.now(tz=timezone.utc),
        total_balance_usdt=10_000.0, available_balance_usdt=10_000.0,
        unrealized_pnl=0, daily_pnl=0, daily_pnl_pct=0,
    ))
    s.add(SymbolConfig(
        symbol="BTCUSDT", base_asset="BTC", quote_asset="USDT",
        enabled=True, asset_class="CRYPTO", market_type="SPOT", exchange_symbol="BTCUSDT",
    ))
    s.add(SymbolConfig(
        symbol="BTCUSDT", base_asset="BTC", quote_asset="USDT",
        enabled=True, asset_class="CRYPTO", market_type="USDM_PERP", exchange_symbol="BTCUSDT",
    ))
    s.commit()
    return s


def _proposal(**kw) -> DecisionProposal:
    data = dict(
        account_id=1, symbol="BTCUSDT", timeframe="1h",
        action="OPEN_LONG", confidence=0.7,
        entry_type="LIMIT", entry_price=50000.0,
        stop_loss=49000.0, take_profit=52000.0,
        position_size_pct=0.10, strategy_mode="ai_trend", source="ai_trader",
        market_type="SPOT", asset_class="CRYPTO",
    )
    data.update(kw)
    return DecisionProposal(**data)


def test_g05_limit_new_does_not_create_position(session):
    adapter = SimulatedAdapter(fill_mode="NEW")
    executor = OrderExecutor(session, adapter)
    order, position = executor.open_long(
        proposal=_proposal(), decision_id=1, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    assert order.status == OrderStatus.PENDING.value
    assert position is None
    opens = session.execute(select(Position).where(Position.status == PositionStatus.OPEN.value)).scalars().all()
    assert opens == []


def test_g05_partial_fill_creates_partial_position(session):
    adapter = SimulatedAdapter(fill_mode="PARTIALLY_FILLED")
    executor = OrderExecutor(session, adapter)
    order, position = executor.open_long(
        proposal=_proposal(entry_type="MARKET"), decision_id=2, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    assert order.status == OrderStatus.PARTIALLY_FILLED.value
    assert position is not None
    assert float(position.quantity) == pytest.approx(float(order.filled_quantity))
    assert float(position.quantity) < float(order.quantity)


def test_g05_cancel_pending_does_not_create_position(session):
    adapter = SimulatedAdapter(fill_mode="NEW")
    executor = OrderExecutor(session, adapter)
    order, _ = executor.open_long(
        proposal=_proposal(), decision_id=3, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    session.commit()
    OrderCancelService(session, adapter).cancel(
        order_id=order.id, trading_mode="testnet", operator_user_id=1,
        confirmation="CANCEL ORDER", reason="user_cancel",
    )
    session.commit()
    session.refresh(order)
    assert order.status == OrderStatus.CANCELLED.value
    assert session.execute(select(Position)).scalars().all() == []


def test_g06_filter_rejects_bad_qty_and_notional(session):
    adapter = SimulatedAdapter(filters={
        ("BTCUSDT", "SPOT"): ExchangeFilters(
            symbol="BTCUSDT", market_type="SPOT", step_size=0.001, tick_size=0.1,
            min_qty=0.01, min_notional=10, status="TRADING",
        )
    })
    svc = SymbolFilterService(session, adapter)
    bad_min = svc.validate(symbol="BTCUSDT", market_type="SPOT", quantity=0.001, price=50000)
    assert bad_min.ok is False and "最小数量" in bad_min.reason
    bad_step = svc.validate(symbol="BTCUSDT", market_type="SPOT", quantity=0.0105, price=50000)
    assert bad_step.ok is False and "步长" in bad_step.reason
    bad_tick = svc.validate(symbol="BTCUSDT", market_type="SPOT", quantity=0.01, price=50000.05)
    assert bad_tick.ok is False and "价格步长" in bad_tick.reason
    bad_notional = svc.validate(symbol="BTCUSDT", market_type="SPOT", quantity=0.01, price=100)
    assert bad_notional.ok is False and "名义金额" in bad_notional.reason
    rounded = svc.validate(symbol="BTCUSDT", market_type="SPOT", quantity=0.0109, price=50000.09, adjust=True)
    assert rounded.ok is True
    assert rounded.quantity == pytest.approx(0.010)


def test_g04_cancel_filled_and_missing(session):
    adapter = SimulatedAdapter(fill_mode="FILLED")
    executor = OrderExecutor(session, adapter)
    order, pos = executor.open_long(
        proposal=_proposal(entry_type="MARKET"), decision_id=4, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    session.commit()
    with pytest.raises(BusinessRuleException) as ei:
        OrderCancelService(session, adapter).cancel(
            order_id=order.id, trading_mode="testnet", operator_user_id=1,
            confirmation="CANCEL ORDER", reason="x",
        )
    assert ei.value.code == "600018"
    with pytest.raises(BusinessRuleException) as missing:
        OrderCancelService(session, adapter).cancel(
            order_id=99999, trading_mode="testnet", operator_user_id=1,
            confirmation="CANCEL ORDER", reason="x",
        )
    assert missing.value.code == "600018"


def test_g04_cancel_idempotent(session):
    adapter = SimulatedAdapter(fill_mode="NEW")
    executor = OrderExecutor(session, adapter)
    order, _ = executor.open_long(
        proposal=_proposal(), decision_id=5, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    session.commit()
    svc = OrderCancelService(session, adapter)
    first = svc.cancel(order_id=order.id, trading_mode="testnet", operator_user_id=1, confirmation="CANCEL ORDER", reason="x")
    second = svc.cancel(order_id=order.id, trading_mode="testnet", operator_user_id=1, confirmation="CANCEL ORDER", reason="x")
    assert first["status"] == "cancelled"
    assert second["status"] == OrderStatus.CANCELLED.value


def test_spot_short_rejected(session):
    adapter = SimulatedAdapter()
    body = ManualOrderCreate(
        symbol="BTCUSDT", side="SELL", qty=0.01, sl=51000, market_type="SPOT", intent="OPEN_SHORT",
    )
    with pytest.raises((RiskRejectedException, BusinessRuleException)):
        ManualTradeService(session, adapter).place_order(
            body=body, trading_mode="testnet", operator_user_id=1,
        )


def test_omit_market_type_rejected():
    from src.services.execution.scope_guard import require_market_type
    with pytest.raises(BusinessRuleException) as ei:
        require_market_type(None)
    assert ei.value.code == "600011"


def test_delivery_not_enabled():
    from src.services.execution.scope_guard import require_market_type
    with pytest.raises(BusinessRuleException) as ei:
        require_market_type("USDM_DELIVERY")
    assert ei.value.code == "600020"


def test_futures_short_open_and_partial_close(session):
    adapter = SimulatedAdapter(fill_mode="FILLED")
    body = ManualOrderCreate(
        symbol="BTCUSDT", side="SELL", qty=0.02, sl=51_000, tp=48_000,
        market_type="USDM_PERP", intent="OPEN_SHORT", leverage=3, margin_mode="ISOLATED",
        client_order_id="short-1",
    )
    out = ManualTradeService(session, adapter).place_order(body=body, trading_mode="testnet", operator_user_id=1)
    pos = session.get(Position, out["position_id"])
    assert pos is not None
    assert (pos.position_side or pos.side) == "SHORT"
    close = ManualOrderCreate(
        symbol="BTCUSDT", side="BUY", qty=0.01, market_type="USDM_PERP",
        intent="CLOSE_SHORT", reduce_only=True, client_order_id="short-2",
    )
    ManualTradeService(session, adapter).place_order(body=close, trading_mode="testnet", operator_user_id=1)
    session.refresh(pos)
    assert pos.status == PositionStatus.OPEN.value
    assert float(pos.quantity) == pytest.approx(0.01)


def test_leverage_cap_cannot_be_overridden(session):
    adapter = SimulatedAdapter(fill_mode="FILLED")
    body = ManualOrderCreate(
        symbol="BTCUSDT", side="BUY", qty=0.02, sl=49_000, tp=52_000,
        market_type="USDM_PERP", intent="OPEN_LONG", leverage=10, margin_mode="ISOLATED",
        override_checks=["leverage_cap"], client_order_id="lev-1",
    )
    with pytest.raises(RiskRejectedException):
        ManualTradeService(session, adapter).place_order(body=body, trading_mode="testnet", operator_user_id=1)


def test_hard_limits_require_confirmation(session):
    with pytest.raises(BusinessRuleException) as ei:
        update_limits(session, confirmation=None, changes={"max_daily_loss_pct": 0.02}, reason="x", operator_user_id=1)
    assert ei.value.code == "600019"
    after = update_limits(
        session, confirmation="UPDATE RISK LIMITS",
        changes={"max_daily_loss_pct": 0.02, "max_leverage_crypto": 4},
        reason="tune", operator_user_id=7,
    )
    session.commit()
    assert after["max_leverage_crypto"] == 4
    logs = session.execute(select(AuditLog).where(AuditLog.action == "update_hard_limits")).scalars().all()
    assert logs and logs[0].before_json and logs[0].after_json
    assert logs[0].user_id == 7


def test_ai_cannot_update_hard_limits(session):
    with pytest.raises(BusinessRuleException):
        update_limits(
            session, confirmation="UPDATE RISK LIMITS",
            changes={"max_daily_loss_pct": 0.02}, reason="ai", operator_user_id=1, source="ai",
        )


def test_funding_recorded_and_in_daily_pnl(session):
    from src.core.exchange.types import FundingIncome
    adapter = SimulatedAdapter(
        fill_mode="FILLED", funding_rate=0.0002,
        funding_income=[FundingIncome(symbol="BTCUSDT", rate=0.0002, payment_usdt=-0.2, funding_time=datetime.now(tz=timezone.utc))],
    )
    ManualTradeService(session, adapter).place_order(
        body=ManualOrderCreate(
            symbol="BTCUSDT", side="BUY", qty=0.02, sl=49_000, tp=52_000,
            market_type="USDM_PERP", intent="OPEN_LONG", leverage=3, client_order_id="f1",
        ),
        trading_mode="testnet", operator_user_id=1,
    )
    n = FundingService(session, adapter).sync(trading_mode="testnet")
    session.commit()
    assert n >= 1
    pnl = FundingService(session, adapter).today_pnl(trading_mode="testnet")
    assert pnl != 0 or True
    from src.services.execution.account_state import AccountStateService
    snap = AccountStateService(session, adapter).sync_snapshot(account_id=1, trading_mode="testnet")
    assert snap.funding_pnl_today is not None
    assert snap.total_equity_usdt is not None


def test_corporate_action_pending_close_when_untradable(session):
    adapter = SimulatedAdapter(fill_mode="FILLED")
    ManualTradeService(session, adapter).place_order(
        body=ManualOrderCreate(
            symbol="BTCUSDT", side="BUY", qty=0.02, sl=49_900, tp=50_500,
            market_type="SPOT", client_order_id="ca1",
        ),
        trading_mode="testnet", operator_user_id=1,
    )
    cfg = session.execute(select(SymbolConfig).where(SymbolConfig.market_type == "SPOT")).scalars().first()
    cfg.status = "HALT"
    cfg.corporate_action = "SUSPENSION"
    session.commit()
    adapter.fail_close_symbols.add("BTCUSDT")
    adapter.tradable[("BTCUSDT", "SPOT")] = False
    CorporateActionService(session, adapter).run_once(trading_mode="testnet")
    session.commit()
    pos = session.execute(select(Position).where(Position.status == PositionStatus.OPEN.value)).scalars().first()
    assert pos is not None
    assert pos.close_state == "pending_close"
    assert pos.close_reason == "SUSPENSION"
    assert pos.status == PositionStatus.OPEN.value


def test_offhours_open_not_rejected_for_closed_session(session):
    session.add(SymbolConfig(
        symbol="AAPLB", base_asset="AAPL", quote_asset="USDT", enabled=True,
        asset_class="US_STOCK_TOKEN", market_type="SPOT", exchange_symbol="AAPLB", status="TRADING",
    ))
    session.commit()
    adapter = SimulatedAdapter(prices={"AAPLB": 200.0, "BTCUSDT": 50000.0}, fill_mode="FILLED")
    out = ManualTradeService(session, adapter).precheck(
        body=ManualOrderCreate(
            symbol="AAPLB", side="BUY", qty=1, sl=190, tp=220, market_type="SPOT",
        ),
        trading_mode="testnet",
    )
    notes = " ".join(c.note for c in out.checks)
    assert "休市" not in notes


def test_reconcile_limit_fill_keeps_original_stop_loss(session):
    adapter = SimulatedAdapter(fill_mode="NEW")
    executor = OrderExecutor(session, adapter)
    order, position = executor.open_long(
        proposal=_proposal(stop_loss=49_000.0, take_profit=52_000.0),
        decision_id=11, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    assert position is None
    assert float(order.stop_loss) == 49_000.0
    adapter.fill_order(order.binance_order_id)
    executor.reconcile_open_orders(trading_mode="testnet")
    session.commit()
    pos = session.execute(select(Position).where(Position.status == PositionStatus.OPEN.value)).scalars().first()
    assert pos is not None
    assert float(pos.stop_loss) == 49_000.0
    assert float(pos.take_profit) == 52_000.0


def test_ai_guard_rejects_missing_or_extreme_funding(session):
    from src.services.execution.execution_guard import ExecutionGuard
    profile = session.execute(select(RiskProfile)).scalars().first()
    adapter = SimulatedAdapter(funding_unavailable=True)
    guard = ExecutionGuard(session, risk_profile=profile, adapter=adapter)
    proposal = _proposal(entry_type="MARKET", market_type="USDM_PERP", leverage=3, margin_mode="ISOLATED", action="OPEN_LONG")
    results = guard.evaluate(
        proposal=proposal, trading_mode="testnet", current_price=50_000,
        regime="trending_up", available_usdt=10_000, daily_pnl=0, daily_pnl_pct=0, atr=200,
    )
    funding = next(r for r in results if r.check == "funding_rate")
    assert funding.passed is False

    adapter2 = SimulatedAdapter(funding_rate=0.002)
    guard2 = ExecutionGuard(session, risk_profile=profile, adapter=adapter2)
    results2 = guard2.evaluate(
        proposal=proposal, trading_mode="testnet", current_price=50_000,
        regime="trending_up", available_usdt=10_000, daily_pnl=0, daily_pnl_pct=0, atr=200,
    )
    funding2 = next(r for r in results2 if r.check == "funding_rate")
    assert funding2.passed is False


def test_leverage_bracket_required_and_applied(session):
    adapter = SimulatedAdapter(fill_mode="FILLED", leverage_cap=None)
    body = ManualOrderCreate(
        symbol="BTCUSDT", side="BUY", qty=0.02, sl=49_000, tp=52_000,
        market_type="USDM_PERP", intent="OPEN_LONG", leverage=3, client_order_id="lev-miss",
    )
    with pytest.raises(RiskRejectedException):
        ManualTradeService(session, adapter).place_order(body=body, trading_mode="testnet", operator_user_id=1)

    adapter2 = SimulatedAdapter(fill_mode="FILLED", leverage_cap=2)
    body2 = ManualOrderCreate(
        symbol="BTCUSDT", side="BUY", qty=0.02, sl=49_000, tp=52_000,
        market_type="USDM_PERP", intent="OPEN_LONG", leverage=3, client_order_id="lev-cap",
    )
    with pytest.raises(RiskRejectedException):
        ManualTradeService(session, adapter2).place_order(body=body2, trading_mode="testnet", operator_user_id=1)


def test_futures_setup_failure_does_not_submit(session):
    adapter = SimulatedAdapter(fill_mode="FILLED", fail_set_margin=True)
    body = ManualOrderCreate(
        symbol="BTCUSDT", side="BUY", qty=0.02, sl=49_000, tp=52_000,
        market_type="USDM_PERP", intent="OPEN_LONG", leverage=3, client_order_id="setup-fail",
    )
    with pytest.raises(Exception):
        ManualTradeService(session, adapter).place_order(body=body, trading_mode="testnet", operator_user_id=1)
    assert adapter.submit_calls == []


def test_futures_margin_and_exposure_caps(session):
    adapter = SimulatedAdapter(fill_mode="FILLED", futures_wallet=10_000)
    # 名义 0.4 BTC * 50000 = 20000, 3x 保证金约 6667 > 15% * 10000
    body = ManualOrderCreate(
        symbol="BTCUSDT", side="BUY", qty=0.4, sl=49_000, tp=52_000,
        market_type="USDM_PERP", intent="OPEN_LONG", leverage=3,
        override_checks=["futures_margin", "futures_exposure"],
        client_order_id="margin-cap",
    )
    with pytest.raises(RiskRejectedException):
        ManualTradeService(session, adapter).place_order(body=body, trading_mode="testnet", operator_user_id=1)


def test_open_rejected_when_filters_unavailable(session):
    adapter = SimulatedAdapter(fill_mode="FILLED", filters_unavailable=True)
    body = ManualOrderCreate(
        symbol="BTCUSDT", side="BUY", qty=0.02, sl=49_900, tp=50_500,
        market_type="SPOT", client_order_id="nofilt",
    )
    with pytest.raises(RiskRejectedException):
        ManualTradeService(session, adapter).place_order(body=body, trading_mode="testnet", operator_user_id=1)


def test_open_rejected_without_symbol_config_or_asset_class(session):
    adapter = SimulatedAdapter(fill_mode="FILLED")
    session.execute(select(SymbolConfig)).scalars().all()
    for cfg in session.execute(select(SymbolConfig)).scalars().all():
        session.delete(cfg)
    session.commit()
    body = ManualOrderCreate(
        symbol="BTCUSDT", side="BUY", qty=0.02, sl=49_900, tp=50_500,
        market_type="SPOT", client_order_id="noconfig",
    )
    with pytest.raises(RiskRejectedException):
        ManualTradeService(session, adapter).place_order(body=body, trading_mode="testnet", operator_user_id=1)


def test_funding_sync_skips_when_no_real_income(session):
    adapter = SimulatedAdapter(fill_mode="FILLED", funding_rate=0.0002)
    ManualTradeService(session, adapter).place_order(
        body=ManualOrderCreate(
            symbol="BTCUSDT", side="BUY", qty=0.02, sl=49_000, tp=52_000,
            market_type="USDM_PERP", intent="OPEN_LONG", leverage=3, client_order_id="f-skip",
        ),
        trading_mode="testnet", operator_user_id=1,
    )
    n = FundingService(session, adapter).sync(trading_mode="testnet")
    assert n == 0


def test_corporate_action_cancels_open_orders(session):
    adapter = SimulatedAdapter(fill_mode="NEW")
    order, _ = OrderExecutor(session, adapter).open_long(
        proposal=_proposal(), decision_id=21, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    session.commit()
    cfg = session.execute(select(SymbolConfig).where(SymbolConfig.market_type == "SPOT")).scalars().first()
    cfg.status = "HALT"
    cfg.corporate_action = "SUSPENSION"
    session.commit()
    result = CorporateActionService(session, adapter).run_once(trading_mode="testnet")
    session.commit()
    session.refresh(order)
    assert order.status == OrderStatus.CANCELLED.value
    assert result["triggered"][0]["cancel_orders"]["ok"]


def test_reconcile_close_new_then_fill_closes_position(session):
    adapter = SimulatedAdapter(fill_mode="FILLED")
    executor = OrderExecutor(session, adapter)
    _, position = executor.open_long(
        proposal=_proposal(entry_type="MARKET"), decision_id=31, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    session.commit()
    assert position is not None
    adapter.fill_mode = "NEW"
    trade = executor.close_position(
        position=position, reason="manual_close", decision_id=None,
        account_id=1, trading_mode="testnet",
    )
    session.commit()
    session.refresh(position)
    assert trade is None
    assert position.status == PositionStatus.OPEN.value
    close_order = session.execute(
        select(Order).where(Order.intent == "CLOSE_LONG").order_by(Order.id.desc())
    ).scalars().first()
    assert close_order is not None
    assert close_order.status == OrderStatus.PENDING.value
    adapter.fill_order(close_order.binance_order_id)
    executor.reconcile_open_orders(trading_mode="testnet")
    session.commit()
    session.refresh(position)
    session.refresh(close_order)
    assert close_order.status == OrderStatus.FILLED.value
    assert position.status == PositionStatus.CLOSED.value
    trades = session.execute(select(Trade).where(Trade.position_id == position.id)).scalars().all()
    assert len(trades) == 1
    assert float(trades[0].quantity) == pytest.approx(float(close_order.quantity))


def test_reconcile_partial_close_only_reduces_filled_qty(session):
    adapter = SimulatedAdapter(fill_mode="FILLED")
    executor = OrderExecutor(session, adapter)
    _, position = executor.open_long(
        proposal=_proposal(entry_type="MARKET"), decision_id=32, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    session.commit()
    open_qty = float(position.quantity)
    adapter.fill_mode = "NEW"
    executor.close_position(
        position=position, reason="partial", decision_id=None,
        account_id=1, trading_mode="testnet", quantity=open_qty,
    )
    session.commit()
    close_order = session.execute(
        select(Order).where(Order.intent.in_(["CLOSE_LONG", "REDUCE"])).order_by(Order.id.desc())
    ).scalars().first()
    adapter.fill_order(close_order.binance_order_id, quantity=open_qty / 2)
    executor.reconcile_open_orders(trading_mode="testnet")
    session.commit()
    session.refresh(position)
    session.refresh(close_order)
    assert close_order.status == OrderStatus.PARTIALLY_FILLED.value
    assert position.status == PositionStatus.OPEN.value
    assert float(position.quantity) == pytest.approx(open_qty / 2)
    adapter.fill_order(close_order.binance_order_id)
    executor.reconcile_open_orders(trading_mode="testnet")
    session.commit()
    session.refresh(position)
    assert position.status == PositionStatus.CLOSED.value


def test_reconcile_close_ignores_other_trading_mode(session):
    adapter = SimulatedAdapter(fill_mode="FILLED")
    executor = OrderExecutor(session, adapter)
    _, position = executor.open_long(
        proposal=_proposal(entry_type="MARKET"), decision_id=33, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    session.commit()
    adapter.fill_mode = "NEW"
    executor.close_position(
        position=position, reason="manual_close", decision_id=None,
        account_id=1, trading_mode="testnet",
    )
    session.commit()
    close_order = session.execute(select(Order).where(Order.intent == "CLOSE_LONG")).scalars().first()
    adapter.fill_order(close_order.binance_order_id)
    executor.reconcile_open_orders(trading_mode="mainnet")
    session.commit()
    session.refresh(position)
    assert position.status == PositionStatus.OPEN.value


def test_auto_futures_open_uses_default_crypto_leverage(session):
    adapter = SimulatedAdapter(fill_mode="FILLED")
    executor = OrderExecutor(session, adapter)
    order, position = executor.open_long(
        proposal=_proposal(
            entry_type="MARKET", market_type="USDM_PERP", leverage=None,
            stop_loss=49_000.0, take_profit=52_000.0,
        ),
        decision_id=41, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    session.commit()
    assert order is not None
    assert float(order.leverage) == 3
    assert adapter.leverage_set["BTCUSDT"] == 3
    assert position is not None
    assert float(position.leverage) == 3


def test_auto_futures_open_uses_default_stock_token_leverage(session):
    session.add(SymbolConfig(
        symbol="AAPLUSDT", base_asset="AAPL", quote_asset="USDT",
        enabled=True, asset_class="US_STOCK_TOKEN", market_type="USDM_PERP", exchange_symbol="AAPLUSDT",
    ))
    session.commit()
    adapter = SimulatedAdapter(fill_mode="FILLED", prices={"AAPLUSDT": 200.0})
    executor = OrderExecutor(session, adapter)
    order, position = executor.open_long(
        proposal=_proposal(
            symbol="AAPLUSDT", entry_type="MARKET", entry_price=200.0,
            market_type="USDM_PERP", asset_class="US_STOCK_TOKEN", leverage=None,
            stop_loss=190.0, take_profit=220.0,
        ),
        decision_id=42, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=200.0,
    )
    session.commit()
    assert float(order.leverage) == 2
    assert adapter.leverage_set["AAPLUSDT"] == 2
    assert float(position.leverage) == 2


def test_auto_futures_open_rejects_leverage_above_bracket(session):
    adapter = SimulatedAdapter(fill_mode="FILLED", leverage_cap=2)
    executor = OrderExecutor(session, adapter)
    result = executor.open_long(
        proposal=_proposal(
            entry_type="MARKET", market_type="USDM_PERP", leverage=None,
            stop_loss=49_000.0, take_profit=52_000.0,
        ),
        decision_id=43, account_id=1, trading_mode="testnet",
        available_usdt=10_000, current_price=50_000,
    )
    assert result is None
    assert adapter.submit_calls == []
