"""Issue #10/#13 contract v1: whitelist, canary scope, rollback slot, overlay."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.common.exception.errors import ServiceException
from src.models import Base
from src.models.lab_candidate import LabCandidate
from src.models.trade import Trade
from src.services.lab.decision_overlay import resolve_overlay
from src.services.lab.lab_service import LabService
from src.services.lab.learning_recorder import LearningRecorder
from src.services.lab.parameter_version_service import ParameterVersionService
from src.services.lab.shadow_runner import simulate_pnl_pct, transform_proposal
from src.services.lab.whitelist import validate_candidate_params


@pytest.fixture
def session():
    engine = create_engine(os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:"))
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        now = datetime.now(tz=timezone.utc)
        for i in range(30):
            s.add(Trade(
                account_id=1, trading_mode="testnet", position_id=i + 1,
                symbol="BTCUSDT", side="LONG", quantity=0.01,
                entry_price=100.0, exit_price=101.0, pnl=1.0, pnl_pct=0.01,
                exit_reason="take_profit", opened_at=now - timedelta(hours=2),
                closed_at=now - timedelta(days=20, minutes=i), holding_seconds=7200,
                market_type="SPOT", asset_class="CRYPTO", position_side="LONG",
            ))
        s.commit()
        yield s


def test_whitelist_rejects_hard_risk_and_min_confidence_and_preference():
    with pytest.raises(ServiceException) as ei:
        validate_candidate_params({"max_daily_loss_pct": 0.5})
    assert ei.value.details["reason_code"] == "params_not_whitelisted"
    with pytest.raises(ServiceException):
        validate_candidate_params({"min_confidence": 0.7})
    with pytest.raises(ServiceException):
        validate_candidate_params({"币种偏好": {"BTCUSDT": 1}})
    with pytest.raises(ServiceException) as sl:
        validate_candidate_params({"sl_mult": 0})
    assert sl.value.details["reason_code"] == "stop_loss_required"
    assert validate_candidate_params({"sl_mult": 0.8, "size_scale": 0.9})["sl_mult"] == 0.8


def test_start_requires_history_passed(session):
    svc = LabService(session)
    row = svc.submit(
        name="need-history", description=None, params={"size_scale": 0.9},
        trading_mode="testnet", user_id=1,
    )
    row.history_status = "failed"
    session.commit()
    with pytest.raises(ServiceException) as ei:
        svc.start_shadow(candidate_id=row.id, user_id=1, trading_mode="testnet")
    assert ei.value.details["reason_code"] == "history_validation_required"


def test_canary_scope_required_and_does_not_replace_live(session):
    svc = LabService(session)
    row = svc.submit(
        name="canary-scope", description=None, params={"sl_mult": 0.8},
        trading_mode="testnet", user_id=1,
    )
    row = svc.start_shadow(candidate_id=row.id, user_id=1, trading_mode="testnet")
    row.shadow_started_at = datetime.now(tz=timezone.utc) - timedelta(days=15)
    from src.models.shadow import ShadowDecision, ShadowEvaluation
    for _ in range(10):
        sd = ShadowDecision(
            shadow_run_id=row.shadow_run_id, real_decision_id=None,
            proposal_json={"symbol": "BTCUSDT", "action": "OPEN_LONG", "entry_price": 100.0},
        )
        session.add(sd)
        session.flush()
        session.add(ShadowEvaluation(
            shadow_decision_id=sd.id, shadow_pnl_sim=0.02,
            evaluated_at=datetime.now(tz=timezone.utc),
        ))
    session.commit()
    with pytest.raises(ServiceException) as ei:
        svc.promote(candidate_id=row.id, user_id=9, trading_mode="testnet")
    assert ei.value.details["reason_code"] == "canary_scope_required"
    with pytest.raises(ServiceException):
        svc.promote(candidate_id=row.id, user_id=9, trading_mode="testnet", canary_scope={"symbols": []})

    live_before = ParameterVersionService(session).current_live("testnet")
    row = svc.promote(
        candidate_id=row.id, user_id=9, trading_mode="testnet",
        canary_scope={"symbols": ["BTCUSDT"]},
    )
    assert row.stage == "CANARY"
    versions = ParameterVersionService(session)
    assert versions.current_live("testnet") is live_before
    canary = versions.current_canary("testnet")
    assert canary is not None
    overlay_in = resolve_overlay(session, trading_mode="testnet", symbol="BTCUSDT")
    overlay_out = resolve_overlay(session, trading_mode="testnet", symbol="ETHUSDT")
    assert overlay_in["slot"] == "canary"
    assert overlay_in["params"]["size_scale"] <= 0.2
    assert overlay_out["slot"] in {"live", "default"}
    # 同一标的现货/永续都按 symbol 进入灰度
    overlay_perp = resolve_overlay(session, trading_mode="testnet", symbol="BTCUSDT")
    assert overlay_perp["slot"] == "canary"


def test_rollback_slot_required_and_independent_slots(session):
    svc = LabService(session)
    with pytest.raises(ServiceException) as ei:
        svc.rollback_version(
            trading_mode="testnet", slot=None, target_version_id=None,
            reason="manual", user_id=9,
        )
    assert ei.value.code == "400002"
    assert ei.value.details["reason_code"] == "rollback_slot_required"


def test_learning_record_idempotent_and_missing_reasoning(session):
    trade = session.query(Trade).order_by(Trade.id.asc()).first()
    rec = LearningRecorder(session)
    first = rec.record_closed_trade(trade)
    second = rec.record_closed_trade(trade)
    session.commit()
    assert first.id == second.id
    payload = rec.to_read(first)
    assert payload["reasoning_missing"] is True
    assert payload["reasoning_text"] is None
    assert payload["pnl_includes_funding"] is False
    assert payload["funding_fee_pnl"] is None


def test_learning_records_filter_before_limit(session):
    rec = LearningRecorder(session)
    trades = session.query(Trade).order_by(Trade.id.asc()).all()
    for trade in trades[:5]:
        rec.record_closed_trade(trade)
    session.commit()
    # 再写入一条更早的 ETH 记录，确认过滤发生在 limit 之前
    eth = Trade(
        account_id=1, trading_mode="testnet", position_id=9001,
        symbol="ETHUSDT", side="LONG", quantity=0.01,
        entry_price=100.0, exit_price=101.0, pnl=1.0, pnl_pct=0.01,
        exit_reason="take_profit", opened_at=trades[0].opened_at,
        closed_at=trades[0].closed_at, holding_seconds=7200,
        market_type="SPOT", asset_class="CRYPTO", position_side="LONG",
    )
    session.add(eth)
    session.flush()
    rec.record_closed_trade(eth)
    session.commit()
    rows = rec.list_records(trading_mode="testnet", symbol="ETHUSDT", limit=1)
    assert len(rows) == 1
    assert rows[0]["symbol"] == "ETHUSDT"


def test_perp_learning_record_includes_funding(session):
    from src.models.funding_payment import FundingPayment

    now = datetime.now(tz=timezone.utc)
    trade = Trade(
        account_id=1, trading_mode="testnet", position_id=8001,
        symbol="BTCUSDT", side="LONG", quantity=1.0,
        entry_price=100.0, exit_price=110.0, pnl=10.0, pnl_pct=0.10,
        exit_reason="take_profit", opened_at=now - timedelta(hours=8),
        closed_at=now, holding_seconds=28800,
        market_type="USDM_PERP", asset_class="CRYPTO", position_side="LONG",
    )
    session.add(trade)
    session.add(FundingPayment(
        account_id=1, trading_mode="testnet", symbol="BTCUSDT",
        position_id=8001, rate=0.0001, payment_usdt=-2.0,
        funding_time=now - timedelta(hours=1), market_type="USDM_PERP",
    ))
    session.flush()
    row = LearningRecorder(session).record_closed_trade(trade)
    session.commit()
    payload = LearningRecorder(session).to_read(row)
    assert payload["funding_fee_pnl"] == pytest.approx(-2.0)
    assert payload["pnl"] == pytest.approx(8.0)
    assert payload["pnl_includes_funding"] is True


def test_canary_baseline_filters_before_limit(session):
    svc = LabService(session)
    row = svc.submit(
        name="baseline", description=None, params={"sl_mult": 0.8},
        trading_mode="testnet", user_id=1,
    )
    row.stage = "CANARY"
    row.canary_started_at = datetime.now(tz=timezone.utc) - timedelta(days=8)
    row.applied_version_id = 1
    now = datetime.now(tz=timezone.utc)
    for i in range(10):
        session.add(Trade(
            account_id=1, trading_mode="testnet", position_id=2000 + i,
            symbol="BTCUSDT", side="LONG", quantity=0.01,
            entry_price=100.0, exit_price=101.0, pnl=1.0, pnl_pct=0.01,
            exit_reason="take_profit", opened_at=now - timedelta(hours=2),
            closed_at=now - timedelta(minutes=i), holding_seconds=7200,
            market_type="SPOT", asset_class="CRYPTO", position_side="LONG",
            parameter_version_id=1,
        ))
    session.commit()
    evidence = svc._canary_evidence(row)
    assert evidence["trades"] == 10
    assert evidence["baseline_net"] > 0


def test_strategy_weights_scale_position_size():
    from src.services.lab.decision_overlay import apply_params_to_proposal
    from src.services.strategy.proposal import DecisionProposal

    proposal = DecisionProposal(
        account_id=1, symbol="BTCUSDT", timeframe="1h",
        action="OPEN_LONG", confidence=0.7, entry_price=100.0,
        stop_loss=95.0, take_profit=110.0, position_size_pct=0.10,
        strategy_mode="ai_trend", source="ai_trader",
    )
    out = apply_params_to_proposal(proposal, {"strategy_weights": {"ai_trend": 0.5}, "size_scale": 1.0})
    assert out.position_size_pct == pytest.approx(0.05)


def _promote_to_canary(session, svc, *, params):
    row = svc.submit(
        name="canary-weight", description=None, params=params,
        trading_mode="testnet", user_id=1,
    )
    row = svc.start_shadow(candidate_id=row.id, user_id=1, trading_mode="testnet")
    row.shadow_started_at = datetime.now(tz=timezone.utc) - timedelta(days=15)
    from src.models.shadow import ShadowDecision, ShadowEvaluation
    for _ in range(10):
        sd = ShadowDecision(
            shadow_run_id=row.shadow_run_id, real_decision_id=None,
            proposal_json={"symbol": "BTCUSDT", "action": "OPEN_LONG", "entry_price": 100.0},
        )
        session.add(sd)
        session.flush()
        session.add(ShadowEvaluation(
            shadow_decision_id=sd.id, shadow_pnl_sim=0.02,
            evaluated_at=datetime.now(tz=timezone.utc),
        ))
    session.commit()
    return svc.promote(
        candidate_id=row.id, user_id=9, trading_mode="testnet",
        canary_scope={"symbols": ["BTCUSDT"]},
    )


def _promote_to_live(session, svc, row):
    row.canary_started_at = datetime.now(tz=timezone.utc) - timedelta(days=8)
    now = datetime.now(tz=timezone.utc)
    for i in range(10):
        session.add(Trade(
            account_id=1, trading_mode="testnet", position_id=3000 + i,
            symbol="BTCUSDT", side="LONG", quantity=0.01,
            entry_price=100.0, exit_price=102.0, pnl=2.0, pnl_pct=0.02,
            exit_reason="take_profit", opened_at=now - timedelta(hours=3),
            closed_at=now - timedelta(minutes=i), holding_seconds=7200,
            market_type="SPOT", asset_class="CRYPTO", position_side="LONG",
            parameter_version_id=row.applied_version_id,
        ))
    session.commit()
    return svc.promote(candidate_id=row.id, user_id=9, trading_mode="testnet")


def test_canary_strategy_weight_cannot_exceed_cap(session):
    from src.services.lab.decision_overlay import apply_params_to_proposal
    from src.services.strategy.proposal import DecisionProposal

    svc = LabService(session)
    _promote_to_canary(session, svc, params={"strategy_weights": {"ai_trend": 2.0}, "size_scale": 1.0})
    overlay = resolve_overlay(session, trading_mode="testnet", symbol="BTCUSDT")
    assert overlay["in_canary_scope"] is True
    proposal = DecisionProposal(
        account_id=1, symbol="BTCUSDT", timeframe="1h",
        action="OPEN_LONG", confidence=0.7, entry_price=100.0,
        stop_loss=95.0, take_profit=110.0, position_size_pct=0.10,
        strategy_mode="ai_trend", source="ai_trader",
    )
    out = apply_params_to_proposal(proposal, overlay["params"])
    effective = float(out.position_size_pct) / 0.10
    assert effective <= 0.2 + 1e-9


def test_manual_live_rollback_without_previous_uses_half_size(session):
    from src.services.lab.evolution_controller import EvolutionController

    svc = LabService(session)
    row = _promote_to_canary(session, svc, params={"sl_mult": 0.8})
    row = _promote_to_live(session, svc, row)
    live = ParameterVersionService(session).current_live("testnet")
    assert live is not None
    assert live.previous_version_id is None
    svc.rollback_version(
        trading_mode="testnet", slot="live", target_version_id=None,
        reason="manual first live", user_id=9,
    )
    assert ParameterVersionService(session).current_live("testnet") is None
    overlay = resolve_overlay(session, trading_mode="testnet", symbol="ETHUSDT")
    assert overlay["params"]["size_scale"] == pytest.approx(0.5)
    assert EvolutionController(session).is_paused("testnet") is False


def test_auto_live_rollback_without_previous_uses_half_size(session):
    from decimal import Decimal

    from src.models.account import AccountSnapshot
    from src.models.account_entity import RiskProfile
    from src.services.lab.evolution_controller import EvolutionController

    session.add(RiskProfile(
        account_id=1, name="default", version=1, active=True,
        max_position_size_pct=Decimal("0.20"), max_daily_loss_pct=Decimal("0.03"),
        max_consecutive_losses=3, max_single_risk_pct=Decimal("0.01"),
        min_rr_ratio=Decimal("1.50"), sl_atr_min_mult=Decimal("0.50"),
        sl_atr_max_mult=Decimal("5.00"),
    ))
    session.add(AccountSnapshot(
        account_id=1, trading_mode="testnet",
        snapshot_at=datetime.now(tz=timezone.utc),
        total_balance_usdt=10_000, available_balance_usdt=10_000,
        unrealized_pnl=0, daily_pnl=-250, daily_pnl_pct=-0.025,
    ))
    session.commit()

    svc = LabService(session)
    row = _promote_to_canary(session, svc, params={"sl_mult": 0.8})
    _promote_to_live(session, svc, row)
    live = ParameterVersionService(session).current_live("testnet")
    assert live is not None and live.previous_version_id is None
    rolled = EvolutionController(session).check_auto_rollback(trading_mode="testnet")
    session.commit()
    assert rolled >= 1
    assert ParameterVersionService(session).current_live("testnet") is None
    overlay = resolve_overlay(session, trading_mode="testnet", symbol="ETHUSDT")
    assert overlay["params"]["size_scale"] == pytest.approx(0.5)
    assert EvolutionController(session).is_paused("testnet") is False


def test_canary_rollback_without_previous_clears_canary_only(session):
    svc = LabService(session)
    _promote_to_canary(session, svc, params={"sl_mult": 0.8})
    svc.rollback_version(
        trading_mode="testnet", slot="canary", target_version_id=None,
        reason="clear canary", user_id=9,
    )
    versions = ParameterVersionService(session)
    assert versions.current_canary("testnet") is None
    overlay = resolve_overlay(session, trading_mode="testnet", symbol="BTCUSDT")
    assert overlay["slot"] in {"live", "default"}
    assert overlay["params"]["size_scale"] == pytest.approx(1.0)


def test_short_shadow_pnl_and_stop_direction():
    base = {
        "action": "OPEN_SHORT", "entry_price": 100.0, "stop_loss": 110.0,
        "take_profit": 90.0, "position_size_pct": 0.1, "market_type": "USDM_PERP",
    }
    out = transform_proposal(base, {"sl_mult": 0.5, "tp_mult": 2.0})
    assert out["stop_loss"] == 105.0
    assert out["take_profit"] == 80.0
    assert simulate_pnl_pct(out, 106.0) == pytest.approx(-0.005)
    spot = transform_proposal({**base, "market_type": "SPOT"}, {"sl_mult": 1.0})
    assert spot["action"] == "HOLD"


def test_terminate_applied_candidate_conflict(session):
    svc = LabService(session)
    row = svc.submit(
        name="in-use", description=None, params={"sl_mult": 0.8},
        trading_mode="testnet", user_id=1,
    )
    row = svc.start_shadow(candidate_id=row.id, user_id=1, trading_mode="testnet")
    row.shadow_started_at = datetime.now(tz=timezone.utc) - timedelta(days=15)
    from src.models.shadow import ShadowDecision, ShadowEvaluation
    for _ in range(10):
        sd = ShadowDecision(
            shadow_run_id=row.shadow_run_id, real_decision_id=None,
            proposal_json={"symbol": "BTCUSDT", "action": "OPEN_LONG", "entry_price": 100.0},
        )
        session.add(sd)
        session.flush()
        session.add(ShadowEvaluation(
            shadow_decision_id=sd.id, shadow_pnl_sim=0.02,
            evaluated_at=datetime.now(tz=timezone.utc),
        ))
    session.commit()
    row = svc.promote(
        candidate_id=row.id, user_id=9, trading_mode="testnet",
        canary_scope={"symbols": ["BTCUSDT"]},
    )
    with pytest.raises(ServiceException) as ei:
        svc.terminate(candidate_id=row.id, user_id=1, trading_mode="testnet", reason="stop")
    assert ei.value.details["reason_code"] == "candidate_in_use"
    assert session.get(LabCandidate, row.id).stage == "CANARY"
