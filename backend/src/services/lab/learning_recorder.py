"""Idempotent close → experience_store learning records (E-02)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models.decision import AIDecision
from src.models.experience import ExperienceRecord
from src.models.funding_payment import FundingPayment
from src.models.regime import RegimeSnapshot
from src.models.trade import Trade


class LearningRecorder:
    def __init__(self, session: Session):
        self._session = session

    def record_closed_trade(self, trade: Trade) -> ExperienceRecord | None:
        existing = (
            self._session.execute(
                select(ExperienceRecord)
                .where(ExperienceRecord.trade_id == trade.id)
            )
            .scalars()
            .first()
        )
        if existing is not None:
            return existing

        decision = self._session.get(AIDecision, trade.ai_decision_id) if trade.ai_decision_id else None
        reasoning_text = None
        reasoning_missing = True
        if decision is not None and decision.reasoning:
            if isinstance(decision.reasoning, list):
                reasoning_text = json.dumps(decision.reasoning, ensure_ascii=False)
            else:
                reasoning_text = str(decision.reasoning)
            reasoning_missing = False

        regime_at_close = self._latest_regime(trade)
        market_type = trade.market_type or "SPOT"
        is_perp = market_type != "SPOT"
        funding_fee = self._funding_fee(trade) if is_perp else None
        price_pnl = float(trade.pnl or 0)
        qty = float(trade.quantity or 0)
        entry = float(trade.entry_price or 0)
        pnl = price_pnl + (funding_fee or 0.0) if is_perp else price_pnl
        notional = entry * qty
        pnl_pct = (pnl / notional) if is_perp and notional else float(trade.pnl_pct or 0)
        row = ExperienceRecord(
            account_id=trade.account_id,
            trading_mode=trade.trading_mode,
            trade_id=trade.id,
            symbol=trade.symbol,
            timeframe="1h",
            regime=trade.regime or "unknown",
            strategy_mode=trade.strategy_mode or "ai_trend",
            indicator_snapshot=None,
            action="CLOSE_SHORT" if (trade.position_side or trade.side) == "SHORT" else "CLOSE_LONG",
            entry_price=trade.entry_price,
            exit_price=trade.exit_price,
            pnl=pnl,
            pnl_pct=pnl_pct,
            exit_reason=trade.exit_reason,
            holding_seconds=trade.holding_seconds,
            recorded_at=datetime.now(tz=timezone.utc),
            regime_at_close=regime_at_close,
            reasoning_text=reasoning_text,
            reasoning_missing=reasoning_missing,
            market_type=market_type,
            asset_class=trade.asset_class,
            position_side=trade.position_side or trade.side or "LONG",
            parameter_version_id=trade.parameter_version_id,
            funding_fee_pnl=funding_fee,
            decision_id=trade.ai_decision_id,
            opened_at=trade.opened_at,
            closed_at=trade.closed_at,
        )
        self._session.add(row)
        self._session.flush()
        return row

    def list_records(
        self, *, trading_mode: str, symbol: str | None = None, market_type: str | None = None,
        asset_class: str | None = None, position_side: str | None = None,
        from_ts: datetime | None = None, to_ts: datetime | None = None, limit: int = 50,
    ) -> list[dict]:
        stmt = select(ExperienceRecord).where(ExperienceRecord.trading_mode == trading_mode)
        if symbol:
            stmt = stmt.where(ExperienceRecord.symbol == symbol)
        if market_type:
            stmt = stmt.where(ExperienceRecord.market_type == market_type)
        if asset_class:
            stmt = stmt.where(ExperienceRecord.asset_class == asset_class)
        if position_side:
            stmt = stmt.where(ExperienceRecord.position_side == position_side)
        if from_ts:
            stmt = stmt.where(ExperienceRecord.closed_at >= from_ts)
        if to_ts:
            stmt = stmt.where(ExperienceRecord.closed_at <= to_ts)
        rows = list(
            self._session.execute(
                stmt.order_by(ExperienceRecord.id.desc()).limit(limit)
            )
            .scalars()
        )
        return [self.to_read(row) for row in rows]

    def to_read(self, row: ExperienceRecord) -> dict:
        market_type = row.market_type or "SPOT"
        is_perp = market_type != "SPOT"
        return {
            "id": row.id,
            "trade_id": row.trade_id,
            "symbol": row.symbol,
            "asset_class": row.asset_class,
            "market_type": market_type,
            "position_side": row.position_side,
            "trading_mode": row.trading_mode,
            "regime_at_open": row.regime,
            "regime_at_close": row.regime_at_close,
            "reasoning_text": None if row.reasoning_missing else row.reasoning_text,
            "reasoning_missing": bool(row.reasoning_missing) if row.reasoning_missing is not None else row.decision_id is None,
            "pnl": float(row.pnl) if row.pnl is not None else None,
            "pnl_pct": float(row.pnl_pct) if row.pnl_pct is not None else None,
            "funding_fee_pnl": float(row.funding_fee_pnl) if is_perp and row.funding_fee_pnl is not None else None,
            "pnl_includes_funding": bool(is_perp),
            "exit_reason": row.exit_reason,
            "parameter_version_id": row.parameter_version_id,
            "decision_id": row.decision_id,
            "opened_at": row.opened_at.isoformat() if row.opened_at else None,
            "closed_at": (row.closed_at or row.recorded_at).isoformat() if (row.closed_at or row.recorded_at) else None,
        }

    def _latest_regime(self, trade: Trade) -> str | None:
        snap = (
            self._session.execute(
                select(RegimeSnapshot)
                .where(RegimeSnapshot.trading_mode == trade.trading_mode)
                .where(RegimeSnapshot.symbol == trade.symbol)
                .order_by(RegimeSnapshot.snapshot_at.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        return snap.regime if snap is not None else trade.regime

    def _funding_fee(self, trade: Trade) -> float:
        if trade.funding_pnl is not None:
            return float(trade.funding_pnl)
        stmt = (
            select(FundingPayment)
            .where(FundingPayment.trading_mode == trade.trading_mode)
            .where(FundingPayment.symbol == trade.symbol)
        )
        if trade.position_id:
            stmt = stmt.where(FundingPayment.position_id == trade.position_id)
        if trade.opened_at:
            stmt = stmt.where(FundingPayment.funding_time >= trade.opened_at)
        if trade.closed_at:
            stmt = stmt.where(FundingPayment.funding_time <= trade.closed_at)
        rows = list(self._session.execute(stmt).scalars())
        return float(sum(float(r.payment_usdt or 0) for r in rows))
