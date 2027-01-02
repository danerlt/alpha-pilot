"""PositionMonitor — 10 秒循环刷新价格 + 止损/止盈触发 + 日亏损熔断 (spec §6.5)。

V0.1 不依赖 Binance 委托单 (止盈虽然挂在交易所, 但触发判定完全用 ticker
+ 数据库): SL 穿透立即市价平仓, TP 抵达立即市价平仓; 这两个动作走
OrderExecutor.close_long, 因此天然带 trace_id 幂等。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.enums import PositionStatus
from src.core.exchange.adapter import ExchangeAdapter
from src.models.position import Position
from src.models.risk_event import RiskEvent
from src.services.events.contracts import (
    CircuitBreakerTriggered,
    PositionUpdated,
)
from src.services.events.outbox import OutboxWriter
from src.services.execution.account_state import AccountStateService
from src.services.execution.order_executor import OrderExecutor
from src.services.risk.kill_switch import KillSwitchService

logger = logging.getLogger(__name__)


@dataclass
class MonitorResult:
    prices_updated: int = 0
    stop_loss_closed: list[int] = field(default_factory=list)
    take_profit_closed: list[int] = field(default_factory=list)
    circuit_breaker_triggered: bool = False


class PositionMonitor:
    def __init__(
        self,
        session: Session,
        adapter: ExchangeAdapter,
        executor: OrderExecutor,
        account_service: AccountStateService,
        outbox: OutboxWriter | None = None,
    ):
        self._session = session
        self._adapter = adapter
        self._executor = executor
        self._account = account_service
        self._outbox = outbox

    def run_once(
        self,
        *,
        account_id: int,
        trading_mode: str,
        max_daily_loss_pct: float = 0.03,
    ) -> MonitorResult:
        out = MonitorResult()

        positions = self._session.execute(
            select(Position).where(
                Position.account_id == account_id,
                Position.trading_mode == trading_mode,
                Position.status == PositionStatus.OPEN.value,
            )
        ).scalars().all()

        # 1. 刷新价格 + unrealized_pnl
        for pos in positions:
            market_type = pos.market_type or "SPOT"
            try:
                if market_type != "SPOT":
                    metrics = self._adapter.get_futures_metrics(pos.symbol)
                    price = float(metrics.mark_price) if metrics and metrics.mark_price else float(self._adapter.get_ticker(pos.symbol, market_type=market_type).price)
                    pos.mark_price = price
                else:
                    ticker = self._adapter.get_ticker(pos.symbol)
                    price = float(ticker.price)
            except TypeError:
                ticker = self._adapter.get_ticker(pos.symbol)
                price = float(ticker.price)
            except Exception:
                logger.exception("ticker fetch failed for %s", pos.symbol)
                continue
            pos.current_price = price
            pos.price_updated_at = datetime.now(tz=timezone.utc)
            entry = float(pos.entry_price)
            qty = float(pos.quantity)
            side = pos.position_side or pos.side or "LONG"
            if side == "SHORT":
                pos.unrealized_pnl = (entry - price) * qty
                pos.unrealized_pnl_pct = (entry - price) / entry if entry > 0 else 0.0
            else:
                pos.unrealized_pnl = (price - entry) * qty
                pos.unrealized_pnl_pct = (price - entry) / entry if entry > 0 else 0.0
            out.prices_updated += 1
            self._publish(
                aggregate_id=pos.id, account_id=account_id,
                trading_mode=trading_mode, aggregate_type="position",
                event=PositionUpdated(
                    position_id=pos.id, current_price=price,
                    unrealized_pnl=float(pos.unrealized_pnl),
                    unrealized_pnl_pct=float(pos.unrealized_pnl_pct),
                ),
            )
        self._session.flush()

        from src.services.execution.protective_stop_loss import (
            ProtectiveStopLossService,
            protective_close_trace_id,
        )
        from src.services.risk.unrealized_pnl import UnrealizedPnlRiskService

        sl_svc = ProtectiveStopLossService(self._session, self._adapter)
        upnl = UnrealizedPnlRiskService(self._session, self._adapter)
        upnl.monitor_and_act(account_id=account_id, trading_mode=trading_mode)

        # 2. 止损检查：按 sl_protection_status 三分支协同
        for pos in positions:
            if pos.status != PositionStatus.OPEN.value:
                continue  # 上一轮可能已被平
            cur = float(pos.current_price or 0.0)
            if cur <= 0:
                continue
            sl = float(pos.stop_loss)
            side = pos.position_side or pos.side or "LONG"
            status = pos.sl_protection_status or "PENDING"
            market_type = pos.market_type or "SPOT"
            hit = (cur <= sl) if side == "LONG" else (cur >= sl)

            if status in {"UNPROTECTED", "PENDING", "SYNCING"}:
                if not hit:
                    try:
                        sl_svc.ensure_stop_loss(pos)
                    except Exception:
                        logger.exception("auto rehang SL failed position_id=%s", pos.id)
                    status = pos.sl_protection_status or status
                    if status == "UNPROTECTED":
                        self._bump_unprotected_and_maybe_close(pos, account_id, trading_mode, out)
                        continue
                else:
                    status = "UNPROTECTED"

            if status in {"DEGRADED_LOCAL", "UNPROTECTED"}:
                if hit:
                    self._record_risk_event(
                        account_id, trading_mode, pos.id, pos.symbol,
                        "STOP_LOSS_HIT",
                        f"price={cur:.4f} sl={sl:.4f} side={side}",
                    )
                    self._executor.close_position(
                        position=pos, reason="stop_loss",
                        decision_id=None,
                        account_id=account_id, trading_mode=trading_mode,
                        trace_id=protective_close_trace_id(pos.id),
                    )
                    out.stop_loss_closed.append(pos.id)
                continue

            if status == "PROTECTED" and market_type != "SPOT":
                if not hit:
                    self._reset_spot_breach(pos)
                    continue
                self._handle_protected_futures(pos, cur, sl, side, account_id, trading_mode, out)
                continue

            if status == "PROTECTED" and market_type == "SPOT":
                self._handle_protected_spot(pos, cur, sl, account_id, trading_mode, out)
                continue

            if hit:
                self._record_risk_event(
                    account_id, trading_mode, pos.id, pos.symbol,
                    "STOP_LOSS_HIT",
                    f"price={cur:.4f} sl={sl:.4f} side={side}",
                )
                self._executor.close_position(
                    position=pos, reason="stop_loss",
                    decision_id=None,
                    account_id=account_id, trading_mode=trading_mode,
                    trace_id=protective_close_trace_id(pos.id),
                )
                out.stop_loss_closed.append(pos.id)

        # 3. 止盈检查
        for pos in positions:
            if pos.status != PositionStatus.OPEN.value:
                continue
            tp = float(pos.take_profit) if pos.take_profit is not None else None
            cur = float(pos.current_price or 0.0)
            if tp is None or cur <= 0:
                continue
            side = pos.position_side or pos.side or "LONG"
            hit_tp = (cur >= tp) if side == "LONG" else (cur <= tp)
            if hit_tp:
                self._executor.close_position(
                    position=pos, reason="take_profit",
                    decision_id=None,
                    account_id=account_id, trading_mode=trading_mode,
                )
                out.take_profit_closed.append(pos.id)

        # 4. 日亏损熔断检查
        _, daily_pnl_pct = self._account.get_daily_pnl(
            account_id=account_id, trading_mode=trading_mode,
        )
        if daily_pnl_pct <= -max_daily_loss_pct:
            # 去重 (post-Plan5 codereview Risk #1): 监控每 10s 一次, 一旦
            # daily_pnl_pct 持续低于阈值, 不去重会让今天写入几千条相同的
            # CIRCUIT_BREAKER_TRIGGERED, 操作员通过 /api/commands/resolve-breaker
            # 一次只能 resolve 一条 → 永远追不上, 熔断无法人工解除.
            already = KillSwitchService(self._session).has_unresolved_circuit_breaker(
                account_id=account_id, trading_mode=trading_mode,
            )
            if not already:
                self._record_risk_event(
                    account_id, trading_mode, None, None,
                    "CIRCUIT_BREAKER_TRIGGERED",
                    f"daily_pnl_pct={daily_pnl_pct:.4f}",
                )
                self._publish(
                    aggregate_id=None, account_id=account_id,
                    trading_mode=trading_mode, aggregate_type="risk",
                    event=CircuitBreakerTriggered(
                        reason=f"daily_loss:{daily_pnl_pct:.4f}",
                    ),
                )
                # risk.state 快照事件 (webapp 架构 B2): HALTED 联动实时驱动。
                # 延迟 import 避免 risk ↔ execution 域顶层循环依赖。
                from src.services.risk.risk_state import RiskStateService

                RiskStateService(self._session, outbox=self._outbox).publish(
                    trading_mode=trading_mode, account_id=account_id,
                    trace_id=f"breaker_trigger:{trading_mode}",
                )
            out.circuit_breaker_triggered = True

        return out

    _SPOT_BREACH: dict[int, int] = {}
    _UNPROTECTED_CYCLES: dict[int, int] = {}

    def _reset_spot_breach(self, pos) -> None:
        self._SPOT_BREACH.pop(pos.id, None)

    def _bump_unprotected_and_maybe_close(self, pos, account_id, trading_mode, out) -> None:
        from src.configs.app_configs import get_settings
        from src.services.execution.protective_stop_loss import protective_close_trace_id
        from src.services.risk.kill_switch import KillSwitchService

        n = self._UNPROTECTED_CYCLES.get(pos.id, 0) + 1
        self._UNPROTECTED_CYCLES[pos.id] = n
        settings = get_settings()
        mode = trading_mode
        auto_close = True if mode == "mainnet" else bool(getattr(settings, "AUTO_CLOSE_ON_UNPROTECTED_SL", True))
        if n >= 3 and auto_close:
            trade = self._executor.close_position(
                position=pos, reason="protective_sl_fallback_close",
                decision_id=None, account_id=account_id, trading_mode=trading_mode,
                trace_id=protective_close_trace_id(pos.id),
            )
            if trade is None and pos.status == PositionStatus.OPEN.value:
                KillSwitchService(self._session).pause(operator_user_id=None, reason="protective_sl_close_failed")
            else:
                out.stop_loss_closed.append(pos.id)
                self._UNPROTECTED_CYCLES.pop(pos.id, None)

    def _handle_protected_futures(self, pos, cur, sl, side, account_id, trading_mode, out) -> None:
        from src.services.execution.protective_stop_loss import (
            ProtectiveStopLossService,
            protective_close_trace_id,
        )

        sl_svc = ProtectiveStopLossService(self._session, self._adapter)
        if not pos.sl_exchange_order_id:
            sl_svc.ensure_stop_loss(pos)
            return
        try:
            remote = self._adapter.get_order(pos.symbol, pos.sl_exchange_order_id, market_type="USDM_PERP")
        except Exception:
            logger.exception("protected futures get_order failed position_id=%s", pos.id)
            return
        if remote.status == "FILLED":
            sl_svc._settle_stop_fill(pos, float(remote.avg_fill_price or cur), float(remote.filled_quantity or pos.quantity))
            out.stop_loss_closed.append(pos.id)
            return
        penetrated = (cur < sl * 0.995) if side == "LONG" else (cur > sl * 1.005)
        dead = remote.status in {"CANCELED", "EXPIRED", "REJECTED"}
        if remote.status in {"NEW", "PARTIALLY_FILLED"} and not penetrated:
            return
        if dead or penetrated:
            try:
                sl_svc.cancel_stop_loss(pos)
            except Exception:
                logger.warning("cancel residual futures SL failed position_id=%s", pos.id)
            self._executor.close_position(
                position=pos, reason="stop_loss", decision_id=None,
                account_id=account_id, trading_mode=trading_mode,
                trace_id=protective_close_trace_id(pos.id),
            )
            out.stop_loss_closed.append(pos.id)

    def _handle_protected_spot(self, pos, cur, sl, account_id, trading_mode, out) -> None:
        from src.models.audit_log import AuditLog
        from src.services.execution.protective_stop_loss import (
            SPOT_SL_LIMIT_SLIPPAGE_PCT,
            ProtectiveStopLossService,
            protective_close_trace_id,
        )

        sl_svc = ProtectiveStopLossService(self._session, self._adapter)
        sl_limit = sl * (1.0 - SPOT_SL_LIMIT_SLIPPAGE_PCT)
        if pos.sl_order_id:
            from src.models.order import Order
            row = self._session.get(Order, pos.sl_order_id)
            if row is not None and row.price is not None:
                sl_limit = float(row.price)
        if not pos.sl_exchange_order_id:
            return
        try:
            remote = self._adapter.get_order(pos.symbol, pos.sl_exchange_order_id, market_type="SPOT")
        except Exception:
            logger.exception("protected spot get_order failed position_id=%s", pos.id)
            return
        if remote.status == "FILLED":
            sl_svc.apply_unsettled_sl_fills(pos, remote)
            self._reset_spot_breach(pos)
            out.stop_loss_closed.append(pos.id)
            return
        dead = remote.status in {"CANCELED", "EXPIRED", "REJECTED"}
        if dead:
            sl_svc.apply_unsettled_sl_fills(pos, remote)
            if pos.status != PositionStatus.OPEN.value:
                self._reset_spot_breach(pos)
                out.stop_loss_closed.append(pos.id)
                return
            pos.sl_exchange_order_id = None
            pos.sl_order_id = None
            pos.sl_protection_status = "UNPROTECTED"
            self._session.flush()
            self._record_risk_event(
                account_id, trading_mode, pos.id, pos.symbol,
                "PROTECTIVE_SL_FAILED",
                f"spot SL terminal status={remote.status} filled={float(remote.filled_quantity or 0)}",
            )
            if cur <= sl:
                self._executor.close_position(
                    position=pos, reason="stop_loss", decision_id=None,
                    account_id=account_id, trading_mode=trading_mode,
                    trace_id=protective_close_trace_id(pos.id),
                )
                out.stop_loss_closed.append(pos.id)
            else:
                try:
                    sl_svc.ensure_stop_loss(pos)
                except Exception:
                    logger.exception("rehang spot SL after terminal status failed position_id=%s", pos.id)
            self._reset_spot_breach(pos)
            return
        if cur >= sl_limit:
            self._reset_spot_breach(pos)
            return
        if remote.status in {"NEW", "PARTIALLY_FILLED"}:
            if remote.status == "PARTIALLY_FILLED":
                sl_svc.apply_unsettled_sl_fills(pos, remote)
                if pos.status != PositionStatus.OPEN.value:
                    self._reset_spot_breach(pos)
                    out.stop_loss_closed.append(pos.id)
                    return
            n = self._SPOT_BREACH.get(pos.id, 0) + 1
            self._SPOT_BREACH[pos.id] = n
            if n >= 2:
                sl_svc.prepare_spot_close(pos)
                if pos.status == PositionStatus.OPEN.value:
                    self._executor.close_position(
                        position=pos, reason="sl_limit_fallback",
                        decision_id=None, account_id=account_id, trading_mode=trading_mode,
                        trace_id=protective_close_trace_id(pos.id),
                    )
                    self._session.add(AuditLog(
                        account_id=account_id, user_id=None,
                        action="spot_sl_limit_breach_market_fallback",
                        resource_type="position", resource_id=str(pos.id),
                        after_json={"price": cur, "sl_limit": sl_limit},
                    ))
                    out.stop_loss_closed.append(pos.id)
                self._reset_spot_breach(pos)
            return
        self._reset_spot_breach(pos)

    def _record_risk_event(
        self, account_id, trading_mode, position_id, symbol,
        event_type, description,
    ):
        self._session.add(RiskEvent(
            account_id=account_id, trading_mode=trading_mode,
            event_type=event_type, symbol=symbol,
            triggered_at=datetime.now(tz=timezone.utc),
            description=description,
            position_id=position_id,
        ))
        self._session.flush()

    def _publish(
        self, *, aggregate_id, account_id, trading_mode, aggregate_type,
        event,
    ) -> None:
        if self._outbox is None:
            return
        self._outbox.record(
            self._session,
            aggregate_type=aggregate_type, aggregate_id=aggregate_id,
            event=event,
            account_id=account_id, trading_mode=trading_mode,
            trace_id=f"monitor:{datetime.now(tz=timezone.utc).timestamp()}",
        )
