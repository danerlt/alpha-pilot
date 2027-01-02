"""交易所端保护性止损单：开仓后挂单、改价同步、平仓协同、失败兜底。"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.enums import OrderStatus, PositionStatus
from src.common.exception.errors import BusinessRuleException, ServiceException
from src.common.numeric import validate_finite_number
from src.common.response.response_code import ErrorCode
from src.core.exchange.adapter import ExchangeAdapter
from src.core.exchange.retry import ExchangeTemporarilyUnavailable, PermanentExchangeError
from src.core.exchange.types import OrderRequest
from src.models.audit_log import AuditLog
from src.models.order import Order
from src.models.position import Position
from src.models.risk_event import RiskEvent
from src.services.execution.futures_risk import estimate_liquidation_price
from src.services.execution.price_round import ceil_to_tick, floor_to_step, floor_to_tick
from src.utils.log import get_logger

logger = get_logger(__name__)

SPOT_SL_LIMIT_SLIPPAGE_PCT = 0.005
LIQ_BUFFER = 0.005
RETRY_DELAYS = (0.5, 1.5, 3.0)
_SLEEP = time.sleep


def set_sleep(fn) -> None:
    global _SLEEP
    _SLEEP = fn


def protective_close_trace_id(position_id: int) -> str:
    return f"protective_close:{position_id}:{int(time.time() * 1000)}"


def is_protective_sl_order(order: Order) -> bool:
    return bool(getattr(order, "is_protective_sl", False)) or getattr(order, "intent", None) == "PROTECTIVE_SL"


def make_sl_client_order_id(position_id: int) -> str:
    cid = f"ap_sl_{position_id}_{int(time.time() * 1000)}"
    return cid[:36]


class ProtectiveStopLossService:
    def __init__(self, session: Session, adapter: ExchangeAdapter):
        self._session = session
        self._adapter = adapter

    def ensure_stop_loss(self, position: Position, *, replace: bool = False) -> Position:
        if position.status != PositionStatus.OPEN.value:
            position.sl_protection_status = "CLOSED"
            self._session.flush()
            return position
        if self._adapter.trading_mode != position.trading_mode:
            raise ServiceException("adapter trading_mode mismatch", ErrorCode.CONFLICT)
        market_type = position.market_type or "SPOT"
        if replace and position.sl_exchange_order_id:
            if market_type == "SPOT":
                self._cancel_existing(position)
                return self._place_with_retry(position)
            return self._replace_futures(position)
        if position.sl_protection_status == "PROTECTED" and position.sl_exchange_order_id and not replace:
            return position
        return self._place_with_retry(position)

    def cancel_stop_loss(self, position: Position) -> None:
        if not position.sl_exchange_order_id:
            position.sl_protection_status = "CLOSED" if position.status != PositionStatus.OPEN.value else position.sl_protection_status
            self._session.flush()
            return
        self._cancel_existing(position)
        if position.status != PositionStatus.OPEN.value or float(position.quantity or 0) <= 1e-12:
            position.sl_protection_status = "CLOSED"
            position.sl_exchange_order_id = None
            position.sl_order_id = None
        self._session.flush()

    def prepare_spot_close(self, position: Position) -> str | None:
        """SPOT 平仓前必须先撤 STOP_LOSS_LIMIT 释放 locked。返回 'settled' 表示旧止损已成交并已结算。"""
        if (position.market_type or "SPOT") != "SPOT":
            return None
        if not position.sl_exchange_order_id:
            return None
        filled = self._inspect_and_cancel_spot_sl(position)
        if filled:
            return "settled"
        return None

    def after_close_attempt(self, position: Position, *, fully_closed: bool, close_failed: bool) -> None:
        market_type = position.market_type or "SPOT"
        if fully_closed:
            if market_type != "SPOT":
                try:
                    self.cancel_stop_loss(position)
                except Exception:
                    logger.warning("cancel residual futures SL failed position_id=%s", position.id)
            position.sl_protection_status = "CLOSED"
            self._session.flush()
            return
        if close_failed or float(position.quantity or 0) > 1e-12:
            try:
                self.ensure_stop_loss(position, replace=True)
            except Exception as exc:
                self._mark_unprotected(position, str(exc)[:500])

    def _replace_futures(self, position: Position) -> Position:
        old_ex_id = position.sl_exchange_order_id
        old_local_id = position.sl_order_id
        placed = self._place_with_retry(position, keep_old=True)
        if old_ex_id:
            try:
                cancelled = self._adapter.cancel_order(position.symbol, old_ex_id, market_type="USDM_PERP")
                if cancelled.status in {"FILLED", "PARTIALLY_FILLED"}:
                    self._handle_old_futures_filled(position, placed, cancelled)
            except Exception as exc:
                if "-2011" in str(exc) or "Unknown order" in str(exc):
                    try:
                        old = self._adapter.get_order(position.symbol, old_ex_id, market_type="USDM_PERP")
                    except Exception:
                        old = None
                    if old is not None and old.status in {"FILLED", "PARTIALLY_FILLED"}:
                        self._handle_old_futures_filled(position, placed, old)
                else:
                    logger.warning("cancel old futures SL failed position_id=%s err=%s", position.id, exc)
        if old_local_id:
            old_row = self._session.get(Order, old_local_id)
            if old_row is not None and old_row.status in {OrderStatus.PENDING.value, OrderStatus.PARTIALLY_FILLED.value}:
                old_row.status = OrderStatus.CANCELLED.value
        self._session.flush()
        return placed

    def _handle_old_futures_filled(self, position: Position, new_pos: Position, old_order) -> None:
        live_qty = self._live_futures_qty(position)
        if live_qty <= 1e-12:
            if new_pos.sl_exchange_order_id:
                try:
                    self._adapter.cancel_order(position.symbol, new_pos.sl_exchange_order_id, market_type="USDM_PERP")
                except Exception:
                    logger.warning("cancel orphan new SL failed position_id=%s", position.id)
            self._settle_stop_fill(position, float(old_order.avg_fill_price or position.current_price or position.entry_price), float(old_order.filled_quantity or position.quantity))
        else:
            position.quantity = live_qty
            self.ensure_stop_loss(position, replace=True)

    def _live_futures_qty(self, position: Position) -> float:
        try:
            rows = self._adapter.get_futures_positions([position.symbol], raise_on_error=True)
        except Exception:
            return float(position.quantity or 0)
        side = position.position_side or position.side or "LONG"
        for row in rows:
            if row.symbol == position.symbol and row.position_side == side:
                return float(row.quantity)
        return 0.0

    def _place_with_retry(self, position: Position, *, keep_old: bool = False) -> Position:
        last_err = "unknown"
        client_id = make_sl_client_order_id(position.id)
        for attempt, delay in enumerate((0.0, *RETRY_DELAYS), start=1):
            if delay:
                _SLEEP(delay)
            if attempt > 1:
                existing = self._adapter.get_order_by_client_id(position.symbol, client_id, market_type=position.market_type or "SPOT")
                if existing is not None:
                    return self._bind_order(position, existing, client_id)
            try:
                request = self._build_request(position, client_id)
                try:
                    result = self._adapter.submit_order(request, retry_on_transient=False)
                except TypeError:
                    result = self._adapter.submit_order(request)
                return self._bind_order(position, result, client_id)
            except PermanentExchangeError as exc:
                last_err = str(exc)[:500]
                if self._is_unsupported_spot_sl(position, last_err):
                    position.sl_protection_status = "DEGRADED_LOCAL"
                    position.sl_last_error = last_err
                    self._session.flush()
                    self._record_risk(position, "PROTECTIVE_SL_DEGRADED", last_err)
                    return position
                if self._is_immediate_breach(last_err) or self._trigger_already_breached(position):
                    self._protective_close(position, reason="protective_sl_immediate_breach")
                    return position
                break
            except (ExchangeTemporarilyUnavailable, Exception) as exc:
                last_err = str(exc)[:500]
                existing = self._adapter.get_order_by_client_id(position.symbol, client_id, market_type=position.market_type or "SPOT")
                if existing is not None:
                    return self._bind_order(position, existing, client_id)
                if attempt >= 4:
                    break
        if self._trigger_already_breached(position):
            self._protective_close(position, reason="protective_sl_immediate_breach")
            return position
        self._mark_unprotected(position, last_err)
        return position

    def _build_request(self, position: Position, client_id: str) -> OrderRequest:
        market_type = position.market_type or "SPOT"
        sl = validate_finite_number(float(position.stop_loss), field="stop_loss", min_val=0.0, inclusive_min=False)
        qty = validate_finite_number(float(position.quantity), field="quantity", min_val=0.0, inclusive_min=False)
        exch = self._adapter.get_exchange_filters(position.symbol, market_type=market_type)
        if exch is None or exch.tick_size <= 0 or exch.step_size <= 0:
            from src.core.exchange.types import ExchangeFilters
            exch = ExchangeFilters(symbol=position.symbol, market_type=market_type, tick_size=0.01, step_size=0.00001, min_qty=0.0, min_notional=0.0)
        rounded_qty = floor_to_step(qty, exch.step_size)
        if rounded_qty < float(exch.min_qty or 0) or rounded_qty <= 0:
            raise BusinessRuleException("rounded_qty below min_qty", ErrorCode.EXCHANGE_FILTER_FAILED)
        side_label = position.position_side or position.side or "LONG"
        last_price = self._ref_price(position)
        if market_type == "SPOT":
            stop_price = ceil_to_tick(sl, exch.tick_size)
            if not (0 < stop_price < last_price):
                raise BusinessRuleException("现货止损必须低于现价", ErrorCode.STOP_LOSS_VS_LIQUIDATION)
            limit_price = floor_to_tick(stop_price * (1.0 - SPOT_SL_LIMIT_SLIPPAGE_PCT), exch.tick_size)
            if rounded_qty * limit_price < float(exch.min_notional or 0):
                raise BusinessRuleException("现货止损名义金额低于 min_notional", ErrorCode.EXCHANGE_FILTER_FAILED)
            return OrderRequest(
                symbol=position.symbol, side="SELL", order_type="STOP_LOSS_LIMIT",
                quantity=rounded_qty, price=limit_price, stop_price=stop_price,
                client_order_id=client_id, market_type="SPOT", time_in_force="GTC",
            )
        if side_label == "LONG":
            stop_price = ceil_to_tick(sl, exch.tick_size)
        else:
            stop_price = floor_to_tick(sl, exch.tick_size)
        liq = float(position.liquidation_price) if position.liquidation_price is not None else estimate_liquidation_price(
            entry=float(position.entry_price), leverage=float(position.leverage or 1), side=side_label,
        )
        mark = last_price
        if side_label == "LONG":
            if not (liq * (1.0 + LIQ_BUFFER) < stop_price < mark):
                raise BusinessRuleException(f"止损 {stop_price} 未满足强平缓冲", ErrorCode.STOP_LOSS_VS_LIQUIDATION)
        else:
            if not (mark < stop_price < liq * (1.0 - LIQ_BUFFER)):
                raise BusinessRuleException(f"止损 {stop_price} 未满足强平缓冲", ErrorCode.STOP_LOSS_VS_LIQUIDATION)
        close_side = "SELL" if side_label == "LONG" else "BUY"
        hedge = self._adapter.is_hedge_mode()
        pos_side = side_label if hedge else None
        return OrderRequest(
            symbol=position.symbol, side=close_side, order_type="STOP_MARKET",  # type: ignore[arg-type]
            quantity=rounded_qty, stop_price=stop_price, client_order_id=client_id,
            market_type="USDM_PERP", reduce_only=not hedge, working_type="MARK_PRICE",
            position_side=pos_side,  # type: ignore[arg-type]
        )

    def _ref_price(self, position: Position) -> float:
        market_type = position.market_type or "SPOT"
        if market_type != "SPOT":
            metrics = self._adapter.get_futures_metrics(position.symbol)
            if metrics and metrics.mark_price and metrics.mark_price > 0:
                return float(metrics.mark_price)
        try:
            ticker = self._adapter.get_ticker(position.symbol, market_type=market_type)
        except TypeError:
            ticker = self._adapter.get_ticker(position.symbol)
        return float(ticker.price)

    def _bind_order(self, position: Position, result, client_id: str) -> Position:
        now = datetime.now(timezone.utc)
        row = Order(
            account_id=position.account_id, trading_mode=position.trading_mode,
            trace_id=client_id, binance_order_id=result.exchange_order_id,
            symbol=position.symbol, side=result.side, order_type=result.order_type,
            quantity=result.requested_quantity, price=result.price,
            filled_quantity=result.filled_quantity, status=OrderStatus.PENDING.value if result.status == "NEW" else result.status,
            position_id=position.id, submitted_at=now, market_type=position.market_type or "SPOT",
            position_side=position.position_side or position.side, reduce_only=bool(result.reduce_only),
            intent="PROTECTIVE_SL", stop_price=result.stop_price, working_type=result.working_type,
            is_protective_sl=True,
        )
        stop_types = {"STOP_MARKET", "STOP_LOSS_LIMIT", "TAKE_PROFIT_MARKET"}
        filled_now = result.status == "FILLED" and (
            result.order_type not in stop_types or self._trigger_already_breached(position)
        )
        if filled_now:
            row.status = OrderStatus.FILLED.value
            row.filled_at = now
        self._session.add(row)
        self._session.flush()
        position.sl_order_id = row.id
        position.sl_exchange_order_id = result.exchange_order_id
        position.sl_protection_status = "PROTECTED"
        position.sl_last_error = None
        position.sl_synced_at = now
        self._session.flush()
        if filled_now:
            self._settle_stop_fill(position, float(result.avg_fill_price or position.current_price or position.entry_price), float(result.filled_quantity or position.quantity))
        return position

    def _cancel_existing(self, position: Position) -> None:
        ex_id = position.sl_exchange_order_id
        if not ex_id:
            return
        market_type = position.market_type or "SPOT"
        try:
            result = self._adapter.cancel_order(position.symbol, ex_id, market_type=market_type)
        except Exception as exc:
            if "-2011" in str(exc) or "Unknown order" in str(exc):
                try:
                    result = self._adapter.get_order(position.symbol, ex_id, market_type=market_type)
                except Exception:
                    result = None
            else:
                logger.warning("cancel SL failed position_id=%s err=%s", position.id, exc)
                result = None
        if result is not None:
            self.apply_unsettled_sl_fills(position, result)
            if position.status != PositionStatus.OPEN.value:
                return
            if result.status == "FILLED":
                return
        if position.sl_order_id:
            row = self._session.get(Order, position.sl_order_id)
            if row is not None:
                row.status = OrderStatus.CANCELLED.value
        position.sl_exchange_order_id = None
        position.sl_order_id = None
        self._close_if_dust(position)
        self._session.flush()

    def _inspect_and_cancel_spot_sl(self, position: Position) -> bool:
        ex_id = position.sl_exchange_order_id
        if not ex_id:
            return False
        try:
            current = self._adapter.get_order(position.symbol, ex_id, market_type="SPOT")
        except Exception:
            current = None
            try:
                self._cancel_existing(position)
            except Exception:
                position.sl_exchange_order_id = None
                position.sl_order_id = None
                self._session.flush()
            return position.status != PositionStatus.OPEN.value
        if current is not None:
            self.apply_unsettled_sl_fills(position, current)
            if position.status != PositionStatus.OPEN.value:
                return True
            if current.status == "FILLED":
                return True
        self._cancel_existing(position)
        return position.status != PositionStatus.OPEN.value

    def apply_unsettled_sl_fills(self, position: Position, remote) -> None:
        """按交易所累计成交量与本地已结算量的差额扣减仓位，重复调用保持幂等。"""
        remote_filled = float(getattr(remote, "filled_quantity", 0) or 0)
        if remote_filled <= 1e-12:
            return
        local = self._session.get(Order, position.sl_order_id) if position.sl_order_id else None
        if local is None and getattr(remote, "exchange_order_id", None):
            local = self._session.execute(
                select(Order)
                .where(Order.binance_order_id == remote.exchange_order_id)
                .where(Order.position_id == position.id)
            ).scalars().first()
        already = float(local.filled_quantity or 0) if local is not None else 0.0
        delta = remote_filled - already
        if delta <= 1e-12:
            return
        exit_price = float(getattr(remote, "avg_fill_price", None) or position.current_price or position.entry_price)
        self._settle_stop_fill(position, exit_price, delta)
        if local is not None:
            local.filled_quantity = remote_filled
            if remote_filled + 1e-12 >= float(local.quantity or remote_filled):
                local.status = OrderStatus.FILLED.value
            else:
                local.status = OrderStatus.PARTIALLY_FILLED.value
        self._close_if_dust(position)
        if position.status != PositionStatus.OPEN.value:
            self._clear_closed_sl_fields(position)
        self._session.flush()

    def settle_protective_order(self, order: Order, remote) -> None:
        """保护性止损成交必须先扣仓，再允许调用方覆写 Order.filled_quantity。"""
        if not is_protective_sl_order(order) or not order.position_id:
            return
        position = self._session.get(Position, order.position_id)
        if position is None or position.trading_mode != order.trading_mode:
            return
        if position.status == PositionStatus.OPEN.value:
            self.apply_unsettled_sl_fills(position, remote)
        if position.status != PositionStatus.OPEN.value:
            self._clear_closed_sl_fields(position)
            self._session.flush()

    def _clear_closed_sl_fields(self, position: Position) -> None:
        position.sl_order_id = None
        position.sl_exchange_order_id = None
        position.sl_protection_status = "CLOSED"

    def _close_if_dust(self, position: Position) -> None:
        if position.status != PositionStatus.OPEN.value:
            return
        qty = float(position.quantity or 0)
        if qty <= 1e-12:
            position.status = PositionStatus.CLOSED.value
            position.quantity = 0
            position.closed_at = datetime.now(timezone.utc)
            self._clear_closed_sl_fields(position)
            return
        market_type = position.market_type or "SPOT"
        exch = self._adapter.get_exchange_filters(position.symbol, market_type=market_type)
        min_qty = float(getattr(exch, "min_qty", 0) or 0) if exch is not None else 0.0
        min_notional = float(getattr(exch, "min_notional", 0) or 0) if exch is not None else 0.0
        px = float(position.current_price or position.entry_price or 0)
        notional = qty * px if px > 0 else 0.0
        below_min_qty = qty < max(min_qty, 1e-8)
        below_notional = px > 0 and (notional < 5.0 or (min_notional > 0 and notional < min_notional))
        if below_min_qty or (market_type == "SPOT" and below_notional):
            position.status = PositionStatus.CLOSED.value
            position.quantity = 0
            position.closed_at = datetime.now(timezone.utc)
            self._clear_closed_sl_fields(position)

    def _settle_stop_fill(self, position: Position, exit_price: float, filled_qty: float) -> None:
        from src.services.execution.order_executor import OrderExecutor

        executor = OrderExecutor(self._session, self._adapter)
        dummy = Order(
            account_id=position.account_id, trading_mode=position.trading_mode,
            trace_id=f"sl_fill:{position.id}:{int(time.time() * 1000)}"[:64],
            symbol=position.symbol, side="SELL" if (position.position_side or position.side) != "SHORT" else "BUY",
            order_type="MARKET", quantity=filled_qty, filled_quantity=filled_qty,
            avg_fill_price=exit_price, status=OrderStatus.FILLED.value, position_id=position.id,
            submitted_at=datetime.now(timezone.utc), filled_at=datetime.now(timezone.utc),
            market_type=position.market_type or "SPOT", is_protective_sl=True, intent="CLOSE_LONG",
        )
        self._session.add(dummy)
        self._session.flush()
        executor._apply_close_fill(
            position=position, order_row=dummy, filled_qty=min(filled_qty, float(position.quantity or filled_qty)),
            exit_price=exit_price, reason="stop_loss", decision_id=None,
            account_id=position.account_id, trading_mode=position.trading_mode, trace_id=dummy.trace_id,
        )
        if position.status != PositionStatus.OPEN.value:
            self._clear_closed_sl_fields(position)
        self._session.flush()

    def _mark_unprotected(self, position: Position, error: str) -> None:
        position.sl_protection_status = "UNPROTECTED"
        position.sl_last_error = (error or "")[:500]
        self._session.flush()
        self._record_risk(position, "PROTECTIVE_SL_FAILED", error)

    def _record_risk(self, position: Position, event_type: str, description: str) -> None:
        existing = (
            self._session.query(RiskEvent)
            .filter(RiskEvent.account_id == position.account_id)
            .filter(RiskEvent.trading_mode == position.trading_mode)
            .filter(RiskEvent.event_type == event_type)
            .filter(RiskEvent.position_id == position.id)
            .filter(RiskEvent.resolved.is_(False))
            .first()
        )
        if existing is not None:
            return
        self._session.add(RiskEvent(
            account_id=position.account_id, trading_mode=position.trading_mode,
            event_type=event_type, symbol=position.symbol, triggered_at=datetime.now(timezone.utc),
            description=(description or event_type)[:500], resolved=False, position_id=position.id,
        ))
        self._session.flush()

    def _protective_close(self, position: Position, *, reason: str) -> None:
        from src.services.execution.order_executor import OrderExecutor

        if (position.market_type or "SPOT") == "SPOT":
            self.prepare_spot_close(position)
            if position.status != PositionStatus.OPEN.value:
                return
        OrderExecutor(self._session, self._adapter).close_position(
            position=position, reason=reason, decision_id=None,
            account_id=position.account_id, trading_mode=position.trading_mode,
            trace_id=protective_close_trace_id(position.id), skip_sl_hooks=True,
        )
        self._session.add(AuditLog(
            account_id=position.account_id, user_id=None, action=reason,
            resource_type="position", resource_id=str(position.id),
            after_json={"reason": reason, "actor": "system"},
        ))
        self._session.flush()

    def _is_unsupported_spot_sl(self, position: Position, err: str) -> bool:
        if (position.market_type or "SPOT") != "SPOT":
            return False
        text = err.lower()
        return "stop_loss_limit" in text and ("not supported" in text or "unsupported" in text or "-1116" in text)

    def _is_immediate_breach(self, err: str) -> bool:
        return "-2021" in err or "immediately trigger" in err.lower()

    def _trigger_already_breached(self, position: Position) -> bool:
        try:
            px = self._ref_price(position)
        except Exception:
            return False
        sl = float(position.stop_loss)
        side = position.position_side or position.side or "LONG"
        if side == "LONG":
            return px <= sl
        return px >= sl
