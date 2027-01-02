"""ManualTradeService — 手动下单预检/下单/改SLTP (handoff P2 §3.2)。

原则: 人工单与 AI 单走同一 ExecutionGuard 规则 (guard.evaluate 逐项 +
derive_verdict 同源裁决); HALTED 时仅放行 reduce_only 平仓单。
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session

from src.common.enums import MarketType, PositionStatus
from src.common.exception.errors import (
    DBException,
    ParamsException,
    RiskRejectedException,
    ServiceException,
)
from src.common.response.response_code import ErrorCode
from src.core.exchange.adapter import ExchangeAdapter
from src.core.trace.trace_id import generate_manual_trace_id
from src.cruds.account_crud import account_snapshot_crud
from src.cruds.account_entity_crud import risk_profile_crud
from src.cruds.indicator_crud import indicator_snapshot_crud
from src.cruds.order_crud import order_crud
from src.cruds.position_crud import position_crud
from src.cruds.regime_crud import regime_snapshot_crud
from src.models.audit_log import AuditLog
from src.models.order import Order
from src.models.position import Position
from src.schemas.manual_order import ManualOrderCreate, SltpUpdate
from src.services.events.contracts import ManualOverride, PositionUpdated
from src.services.events.outbox import OutboxWriter
from src.services.execution.execution_guard import (
    ExecutionGuard,
    GuardCheckResult,
    derive_verdict,
)
from src.services.execution.futures_risk import default_leverage, is_futures
from src.services.execution.order_executor import OrderExecutor
from src.services.execution.scope_guard import require_market_type
from src.services.execution.symbol_filter import SymbolFilterService
from src.services.risk.kill_switch import KillSwitchService
from src.services.strategy.proposal import DecisionProposal

logger = logging.getLogger(__name__)


# 物理约束 / 资金安全: 永不可覆盖, 即便前端把 key 塞进 override_checks。
NON_OVERRIDABLE = {
    "balance", "position_exists", "close_quantity", "duplicate_position",
    "asset_scope", "symbol_status", "spot_short", "exchange_filters",
    "leverage_cap", "margin_mode", "liq_vs_sl", "funding_rate",
    "futures_margin", "futures_exposure",
    "reconciliation_status", "market_data_freshness",
    "unrealized_pnl_breaker", "unprotected_positions",
}
OVERRIDABLE_BREAKER = {"kill_switch", "daily_loss", "consecutive_losses"}
OVERRIDABLE_SOFT = {
    "review", "chaotic_regime", "rr_ratio", "sl_distance",
    "position_size", "single_risk", "strategy_enabled",
}


def _category_for(check: str) -> str:
    if check in NON_OVERRIDABLE:
        return "physical"
    if check in OVERRIDABLE_BREAKER:
        return "breaker"
    return "soft"


@dataclass
class PrecheckOutcome:
    verdict: str
    halted: bool
    checks: list[GuardCheckResult]
    context: dict = field(default_factory=dict)
    proposal: DecisionProposal | None = None
    position: Position | None = None

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "halted": self.halted,
            "checks": [
                {
                    "check": c.check, "pass": c.passed, "note": c.note,
                    "category": _category_for(c.check),
                }
                for c in self.checks
            ],
            "context": self.context,
        }


class ManualTradeService:
    def __init__(
        self,
        session: Session,
        adapter: ExchangeAdapter,
        outbox: Optional[OutboxWriter] = None,
    ):
        self._session = session
        self._adapter = adapter
        self._outbox = outbox

    def precheck(
        self,
        *,
        body: ManualOrderCreate,
        trading_mode: str,
        account_id: int = 1,
    ) -> PrecheckOutcome:
        market_type = require_market_type(body.market_type)
        halted = KillSwitchService(self._session).should_block_new_trades(
            account_id=account_id, trading_mode=trading_mode,
        )
        intent = body.intent or self._infer_intent(body, market_type)
        is_close = intent in {"CLOSE_LONG", "CLOSE_SHORT", "REDUCE"} or (body.side == "SELL" and market_type == "SPOT")
        is_reduce_close = is_close and (body.reduce_only or market_type == "SPOT" or intent in {"CLOSE_LONG", "CLOSE_SHORT", "REDUCE"})

        checks: list[GuardCheckResult] = []
        if halted and not is_reduce_close:
            checks.append(GuardCheckResult("kill_switch", False, "halted: only reduce-only close allowed"))
        elif halted:
            checks.append(GuardCheckResult("kill_switch", True, "halted (reduce-only close allowed)"))
        else:
            checks.append(GuardCheckResult("kill_switch", True, "not halted"))

        try:
            current_price = float(self._adapter.get_ticker(body.symbol, market_type=market_type).price)
        except TypeError:
            current_price = float(self._adapter.get_ticker(body.symbol).price)

        snap = account_snapshot_crud.find_latest(self._session, trading_mode=trading_mode, account_id=account_id)
        available = float(snap.available_balance_usdt) if snap else 0.0
        daily_pnl = float(snap.daily_pnl) if snap else 0.0
        daily_pnl_pct = float(snap.daily_pnl_pct) if snap else 0.0
        if is_futures(market_type):
            wallet = self._adapter.get_futures_wallet()
            if wallet is not None:
                available = float(wallet.available_usdt)
        ind = indicator_snapshot_crud.find_latest_by_symbol(
            self._session, trading_mode=trading_mode, symbol=body.symbol, account_id=account_id,
        )
        atr = float(ind.atr) if ind is not None and ind.atr is not None else 0.0
        regime_row = regime_snapshot_crud.find_latest_by_symbol(
            self._session, trading_mode=trading_mode, symbol=body.symbol, account_id=account_id,
        )
        regime = regime_row.regime if regime_row else "unknown"

        filt = SymbolFilterService(self._session, self._adapter).validate(
            symbol=body.symbol, market_type=market_type, quantity=body.qty,
            price=body.price, adjust=False, required=not is_close,
        )
        checks.append(GuardCheckResult("exchange_filters", filt.ok, filt.reason if not filt.ok else "filters_ok"))

        position: Position | None = None
        proposal: DecisionProposal | None = None
        entry_price = body.price or current_price
        notional = body.qty * entry_price
        profile = risk_profile_crud.find_active(self._session, account_id=account_id)
        asset_class = None
        cfg = SymbolFilterService(self._session, self._adapter).find_config(body.symbol, market_type)
        if cfg is not None:
            asset_class = cfg.asset_class
        leverage = body.leverage
        if is_futures(market_type) and leverage is None and profile is not None:
            leverage = default_leverage(profile, asset_class)

        if is_close:
            want_side = "SHORT" if intent == "CLOSE_SHORT" else "LONG"
            if intent == "REDUCE" and body.side == "BUY":
                want_side = "SHORT"
            position = self._find_open_position(
                trading_mode=trading_mode, symbol=body.symbol, account_id=account_id,
                market_type=market_type, side=want_side if market_type != "SPOT" else "LONG",
            )
            if position is None:
                checks.append(GuardCheckResult("position_exists", False, f"no open position for {body.symbol}"))
            else:
                checks.append(GuardCheckResult("position_exists", True, f"position_id={position.id}"))
                if body.qty - float(position.quantity) > 1e-8:
                    checks.append(GuardCheckResult(
                        "close_quantity", False,
                        f"卖出/平仓数量超过持仓: qty={body.qty} position={float(position.quantity)}",
                    ))
                elif body.qty + 1e-12 < float(position.quantity):
                    remain = float(position.quantity) - body.qty
                    remain_check = SymbolFilterService(self._session, self._adapter).validate(
                        symbol=body.symbol, market_type=market_type, quantity=remain, price=entry_price,
                        required=False,
                    )
                    if not remain_check.ok:
                        checks.append(GuardCheckResult("close_quantity", False, "剩余数量低于最小交易规则, 只能全部平仓"))
                    else:
                        checks.append(GuardCheckResult("close_quantity", True, f"partial qty={body.qty}"))
                else:
                    checks.append(GuardCheckResult("close_quantity", True, f"qty={body.qty}"))
                close_action = "CLOSE_SHORT" if (position.position_side or position.side) == "SHORT" else "CLOSE_LONG"
                proposal = DecisionProposal(
                    account_id=account_id, symbol=body.symbol, timeframe="manual",
                    action=close_action, confidence=1.0,
                    strategy_mode="manual", source="manual",
                    market_type=market_type, asset_class=asset_class,
                )
        else:
            if market_type == "SPOT" and (intent == "OPEN_SHORT" or body.side == "SELL"):
                checks.append(GuardCheckResult("spot_short", False, "现货禁止做空"))
            action = "OPEN_SHORT" if intent == "OPEN_SHORT" else "OPEN_LONG"
            size_pct_raw = (notional / available) if available > 0 else float("inf")
            if is_futures(market_type) and leverage:
                size_pct_raw = ((notional / leverage) / available) if available > 0 else float("inf")
            balance_overflow = size_pct_raw > 1.0
            proposal = DecisionProposal(
                account_id=account_id, symbol=body.symbol, timeframe="manual",
                action=action, confidence=1.0,
                entry_type=body.type, entry_price=entry_price,
                stop_loss=body.sl, take_profit=body.tp,
                position_size_pct=min(size_pct_raw, 1.0) if size_pct_raw != float("inf") else 1.0,
                strategy_mode="manual", source="manual",
                market_type=market_type, asset_class=asset_class,
                leverage=leverage, margin_mode=body.margin_mode or "ISOLATED",
            )
            if balance_overflow:
                checks.append(GuardCheckResult(
                    "balance", False,
                    f"insufficient_balance:need={notional:.2f} available={available:.2f}",
                ))
            # 资金费率 / 杠杆档位 / 保证金敞口由 ExecutionGuard 统一裁决, 避免手动路径漏检

        if proposal is not None:
            guard = self._build_guard(account_id=account_id)
            guard_results = guard.evaluate(
                proposal=proposal, trading_mode=trading_mode,
                current_price=current_price, regime=regime,
                available_usdt=available, daily_pnl=daily_pnl,
                daily_pnl_pct=daily_pnl_pct, atr=atr,
            )
            existing = {c.check for c in checks}
            checks.extend(r for r in guard_results if r.check not in existing)

        verdict, _ = derive_verdict(checks)
        return PrecheckOutcome(
            verdict=verdict, halted=halted, checks=checks,
            context={
                "current_price": current_price,
                "available_usdt": available,
                "atr": atr,
                "regime": regime,
                "market_type": market_type,
                "intent": intent,
            },
            proposal=proposal, position=position,
        )

    def place_order(
        self,
        *,
        body: ManualOrderCreate,
        trading_mode: str,
        operator_user_id: int,
        account_id: int = 1,
    ) -> dict:
        market_type = require_market_type(body.market_type)
        client_order_id = body.client_order_id or uuid.uuid4().hex[:32]
        trace_id = generate_manual_trace_id(operator_user_id, client_order_id)

        existing = order_crud.get_by_trace_id(self._session, trace_id)
        if existing is not None:
            return self._order_summary(existing, trade_id=None)

        outcome = self.precheck(body=body, trading_mode=trading_mode, account_id=account_id)
        intent = outcome.context.get("intent") or body.intent
        opening = intent in {"OPEN_LONG", "OPEN_SHORT"}

        if opening and body.sl is None:
            raise RiskRejectedException("missing_sl:开仓必须提供 stop_loss, 不可覆盖")

        override_set = set(body.override_checks)
        allowlist = OVERRIDABLE_BREAKER | OVERRIDABLE_SOFT
        failed = [c for c in outcome.checks if not c.passed]
        failed_detail = [{"check": c.check, "note": c.note, "severity": c.severity} for c in failed]
        overridden: list[str] = []
        for c in failed:
            if c.check in NON_OVERRIDABLE:
                raise RiskRejectedException(f"{c.check}:{c.note}")
            if c.check in override_set and c.check in allowlist:
                overridden.append(c.check)
            else:
                raise RiskRejectedException(f"{c.check}:{c.note}")

        executor = OrderExecutor(self._session, self._adapter, outbox=self._outbox)
        if opening:
            side = "SELL" if intent == "OPEN_SHORT" else "BUY"
            pos_side = "SHORT" if intent == "OPEN_SHORT" else "LONG"
            res = executor.manual_open(
                proposal=outcome.proposal, quantity=body.qty, trace_id=trace_id,
                account_id=account_id, trading_mode=trading_mode,
                current_price=float(outcome.context["current_price"]),
                side=side, position_side=pos_side, intent=intent, reduce_only=False,
            )
            if res is None:
                self._session.commit()
                raise ServiceException("手动开仓失败 (交易所异常), 详见 orders 表 error_message")
            order_row, position = res
            summary = self._order_summary(order_row, trade_id=None)
            summary["position_id"] = position.id if position is not None else None
            summary["market_type"] = market_type
        else:
            trade = executor.close_position(
                position=outcome.position, reason="manual",
                decision_id=None, account_id=account_id, trading_mode=trading_mode,
                trace_id=trace_id, quantity=body.qty,
            )
            order_row = order_crud.get_by_trace_id(self._session, trace_id)
            if trade is None and (order_row is None or order_row.status == "failed"):
                self._session.commit()
                raise ServiceException("手动平仓失败 (交易所异常), 详见 orders 表 error_message")
            summary = self._order_summary(order_row, trade_id=trade.id if trade else None)
            summary["position_id"] = outcome.position.id if outcome.position else None
            summary["market_type"] = market_type

        self._audit(
            operator_user_id=operator_user_id, account_id=account_id,
            trading_mode=trading_mode, body=body, trace_id=trace_id,
            verdict=outcome.verdict, overridden=overridden, failed_detail=failed_detail,
        )
        self._session.commit()
        return summary

    @staticmethod
    def _infer_intent(body: ManualOrderCreate, market_type: str) -> str:
        if body.intent:
            return body.intent
        if market_type == MarketType.SPOT.value:
            return "OPEN_LONG" if body.side == "BUY" else "CLOSE_LONG"
        if body.reduce_only:
            return "REDUCE"
        if body.side == "SELL":
            return "OPEN_SHORT"
        return "OPEN_LONG"

    @staticmethod
    def _order_summary(order: Order | None, *, trade_id: int | None) -> dict:
        return {
            "order_id": order.id if order else None,
            "trace_id": order.trace_id if order else None,
            "status": order.status if order else None,
            "position_id": order.position_id if order else None,
            "trade_id": trade_id,
            "market_type": order.market_type if order else None,
        }

    def _audit(
        self, *, operator_user_id: int, account_id: int,
        trading_mode: str, body: ManualOrderCreate, trace_id: str,
        verdict: str, overridden: list[str], failed_detail: list[dict],
    ) -> None:
        breaker_overridden = set(overridden) & OVERRIDABLE_BREAKER
        if not overridden:
            action = "manual_order"
        elif breaker_overridden:
            action = "manual_order_override_breaker"
        else:
            action = "manual_order_override"

        before = {"verdict": verdict, "failed": failed_detail}
        after = {
            "symbol": body.symbol, "side": body.side, "qty": body.qty,
            "sl": body.sl, "tp": body.tp, "reduce_only": body.reduce_only,
            "override_checks": overridden, "operator_user_id": operator_user_id,
            "market_type": body.market_type, "intent": body.intent,
        }
        self._session.add(AuditLog(
            account_id=account_id, user_id=operator_user_id,
            action=action, resource_type="order", resource_id=trace_id,
            before_json=before, after_json=after,
        ))
        self._session.flush()
        if self._outbox is not None:
            reason = f"override={overridden} trace_id={trace_id}" if overridden else f"trace_id={trace_id}"
            self._outbox.record(
                self._session,
                aggregate_type="manual_op", aggregate_id=None,
                event=ManualOverride(
                    operator_user_id=operator_user_id,
                    action=action, target=f"{body.symbol}:{body.side}",
                    reason=reason,
                ),
                account_id=account_id, trading_mode=trading_mode, trace_id=trace_id,
            )

    def update_sltp(
        self,
        *,
        position_id: int,
        body: SltpUpdate,
        trading_mode: str,
        operator_user_id: int,
        account_id: int = 1,
    ) -> dict:
        if body.stop_loss is None and body.take_profit is None:
            raise ParamsException("stop_loss 与 take_profit 至少给一个")

        position = self._session.get(Position, position_id)
        if (
            position is None
            or position.trading_mode != trading_mode
            or position.status != PositionStatus.OPEN.value
        ):
            raise DBException(error_code=ErrorCode.NOT_FOUND, message=f"open position id={position_id} not found")

        try:
            current_price = float(self._adapter.get_ticker(position.symbol, market_type=position.market_type or "SPOT").price)
        except TypeError:
            current_price = float(self._adapter.get_ticker(position.symbol).price)
        profile = risk_profile_crud.find_active(self._session, account_id=account_id)
        ind = indicator_snapshot_crud.find_latest_by_symbol(
            self._session, trading_mode=trading_mode, symbol=position.symbol, account_id=account_id,
        )
        atr = float(ind.atr) if ind is not None and ind.atr is not None else 0.0
        side = position.position_side or position.side or "LONG"

        if body.stop_loss is not None:
            if side == "LONG" and body.stop_loss >= current_price:
                raise RiskRejectedException(f"sl_direction: stop_loss={body.stop_loss} >= current_price={current_price} (多头 SL 必须低于现价)")
            if side == "SHORT" and body.stop_loss <= current_price:
                raise RiskRejectedException(f"sl_direction: stop_loss={body.stop_loss} <= current_price={current_price} (空头 SL 必须高于现价)")
            if atr > 0 and profile is not None:
                distance = abs(current_price - body.stop_loss)
                lo = float(profile.sl_atr_min_mult) * atr
                hi = float(profile.sl_atr_max_mult) * atr
                if not (lo <= distance <= hi):
                    raise RiskRejectedException(f"sl_distance_out_of_range:{distance:.4f} not in [{lo:.4f}, {hi:.4f}]")
        if body.take_profit is not None:
            if side == "LONG" and body.take_profit <= current_price:
                raise RiskRejectedException(f"tp_direction: take_profit={body.take_profit} <= current_price={current_price} (多头 TP 必须高于现价)")
            if side == "SHORT" and body.take_profit >= current_price:
                raise RiskRejectedException(f"tp_direction: take_profit={body.take_profit} >= current_price={current_price} (空头 TP 必须低于现价)")

        before = {
            "stop_loss": float(position.stop_loss) if position.stop_loss else None,
            "take_profit": float(position.take_profit) if position.take_profit else None,
        }
        if body.stop_loss is not None:
            position.stop_loss = body.stop_loss
            position.sl_protection_status = "SYNCING"
        if body.take_profit is not None:
            position.take_profit = body.take_profit
        self._session.flush()
        if body.stop_loss is not None:
            from src.services.execution.protective_stop_loss import ProtectiveStopLossService
            ProtectiveStopLossService(self._session, self._adapter).ensure_stop_loss(position, replace=True)
        after = {
            "stop_loss": float(position.stop_loss) if position.stop_loss else None,
            "take_profit": float(position.take_profit) if position.take_profit else None,
        }
        self._session.add(AuditLog(
            account_id=account_id, user_id=operator_user_id,
            action="manual_sltp_update", resource_type="position",
            resource_id=str(position_id), before_json=before, after_json=after,
        ))
        self._session.flush()
        if self._outbox is not None:
            self._outbox.record(
                self._session,
                aggregate_type="position", aggregate_id=position.id,
                event=PositionUpdated(
                    position_id=position.id, current_price=current_price,
                    unrealized_pnl=float(position.unrealized_pnl or 0),
                    unrealized_pnl_pct=float(position.unrealized_pnl_pct or 0),
                ),
                account_id=account_id, trading_mode=trading_mode,
                trace_id=f"manual_sltp:{position.id}:{operator_user_id}",
            )
        self._session.commit()
        return {"position_id": position.id, **after}

    def _build_guard(self, *, account_id: int) -> ExecutionGuard:
        profile = risk_profile_crud.find_active(self._session, account_id=account_id)
        if profile is None:
            raise ServiceException(f"no active risk_profile for account_id={account_id}")
        return ExecutionGuard(self._session, risk_profile=profile, adapter=self._adapter)

    def _find_open_position(
        self, *, trading_mode: str, symbol: str, account_id: int,
        market_type: str = "SPOT", side: str | None = None,
    ) -> Position | None:
        rows = position_crud.find_by_status(self._session, [PositionStatus.OPEN.value])
        for p in rows:
            if p.account_id != account_id or p.trading_mode != trading_mode or p.symbol != symbol:
                continue
            if (p.market_type or "SPOT") != market_type:
                continue
            if side and (p.position_side or p.side) != side:
                continue
            return p
        return None
