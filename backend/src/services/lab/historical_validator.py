"""Historical validation gate on QUEUED candidates (E-06 / Q2)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models.decision import AIDecision
from src.models.lab_candidate import LabCandidate
from src.models.trade import Trade
from src.services.lab.evolution_config import get_thresholds
from src.services.lab.parameter_version_service import ParameterVersionService
from src.services.lab.whitelist import merge_params


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _max_drawdown(returns: list[float]) -> float:
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    for r in returns:
        equity += r
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    return max_dd


class HistoricalValidator:
    def __init__(self, session: Session):
        self._session = session

    def validate(self, candidate: LabCandidate) -> dict:
        thresholds = get_thresholds(self._session, candidate.trading_mode)
        trades = list(
            self._session.execute(
                select(Trade)
                .where(Trade.trading_mode == candidate.trading_mode)
                .order_by(Trade.closed_at.desc())
            )
            .scalars()
        )
        min_trades = int(thresholds["history_min_trades"])
        min_days = int(thresholds["history_min_days"])
        sample = trades[: max(min_trades, len(trades))]
        if len(trades) >= min_trades:
            sample = trades[:min_trades]
        elif trades:
            newest = _aware(trades[0].closed_at)
            oldest = _aware(trades[-1].closed_at)
            span_days = ((newest - oldest).total_seconds() / 86400) if newest and oldest else 0
            if span_days < min_days:
                return self._fail(candidate, "insufficient_history_samples", {
                    "sample_count": len(trades), "span_days": span_days,
                    "required_trades": min_trades, "required_days": min_days,
                })
            sample = trades
        else:
            return self._fail(candidate, "insufficient_history_samples", {
                "sample_count": 0, "required_trades": min_trades, "required_days": min_days,
            })

        fee = float(thresholds["history_fee_rate"])
        slip = float(thresholds["history_slippage"])
        cost = 2 * (fee + slip)
        live_params = ParameterVersionService(self._session).live_params(candidate.trading_mode)
        params = merge_params(live_params, candidate.params_json)

        baseline_rets: list[float] = []
        candidate_rets: list[float] = []
        for trade in reversed(sample):
            if (trade.market_type or "SPOT") == "SPOT" and (trade.position_side or trade.side) == "SHORT":
                return self._fail(candidate, "spot_short_forbidden", {"trade_id": trade.id})
            base = float(trade.pnl_pct or 0) - cost
            cand = self._simulate_candidate_return(trade, params, live_params, cost)
            baseline_rets.append(base)
            candidate_rets.append(cand)

        baseline_net = sum(baseline_rets)
        candidate_net = sum(candidate_rets)
        baseline_dd = _max_drawdown(baseline_rets)
        candidate_dd = _max_drawdown(candidate_rets)
        dd_limit = baseline_dd * (1 + float(thresholds["history_max_dd_rel"]))
        passed = candidate_net >= baseline_net and candidate_dd <= dd_limit + 1e-12
        result = {
            "passed": passed,
            "sample_count": len(sample),
            "from": _aware(sample[-1].closed_at).isoformat() if sample else None,
            "to": _aware(sample[0].closed_at).isoformat() if sample else None,
            "fee_rate": fee,
            "slippage": slip,
            "cost_round_trip": cost,
            "baseline_net": baseline_net,
            "candidate_net": candidate_net,
            "baseline_max_drawdown": baseline_dd,
            "candidate_max_drawdown": candidate_dd,
            "reason": None if passed else "candidate_underperformed_or_drawdown",
        }
        candidate.history_status = "passed" if passed else "failed"
        candidate.history_result = result
        candidate.history_checked_at = datetime.now(tz=timezone.utc)
        self._session.flush()
        return result

    def _simulate_candidate_return(self, trade: Trade, params: dict, live_params: dict, cost: float) -> float:
        raw = float(trade.pnl_pct or 0)
        size_scale = float(params.get("size_scale") or 1.0)
        live_scale = float(live_params.get("size_scale") or 1.0) or 1.0
        scaled = raw * (size_scale / live_scale)
        decision = self._session.get(AIDecision, trade.ai_decision_id) if trade.ai_decision_id else None
        if decision is None or not decision.entry_price:
            return scaled - cost
        entry = float(decision.entry_price)
        sl = float(decision.stop_loss) if decision.stop_loss else None
        tp = float(decision.take_profit) if decision.take_profit else None
        exit_price = float(trade.exit_price)
        side = trade.position_side or trade.side or "LONG"
        sl_mult = float(params.get("sl_mult") or 1.0)
        tp_mult = float(params.get("tp_mult") or 1.0)
        if sl:
            if side == "SHORT":
                new_sl = entry + (sl - entry) * sl_mult
                hit_sl = exit_price >= new_sl
            else:
                new_sl = entry - (entry - sl) * sl_mult
                hit_sl = exit_price <= new_sl
            if hit_sl:
                raw = ((entry - new_sl) / entry) if side == "SHORT" else ((new_sl - entry) / entry)
        if tp:
            if side == "SHORT":
                new_tp = entry - (entry - tp) * tp_mult
                hit_tp = exit_price <= new_tp
            else:
                new_tp = entry + (tp - entry) * tp_mult
                hit_tp = exit_price >= new_tp
            if hit_tp and not (sl and ((side == "SHORT" and exit_price >= (entry + (sl - entry) * sl_mult)) or (side != "SHORT" and exit_price <= (entry - (entry - sl) * sl_mult)))):
                raw = ((entry - new_tp) / entry) if side == "SHORT" else ((new_tp - entry) / entry)
        return raw * (size_scale / live_scale) - cost

    def _fail(self, candidate: LabCandidate, reason: str, extra: dict) -> dict:
        result = {"passed": False, "reason": reason, **extra}
        candidate.history_status = "failed"
        candidate.history_result = result
        candidate.history_checked_at = datetime.now(tz=timezone.utc)
        self._session.flush()
        return result
