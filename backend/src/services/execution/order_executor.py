"""OrderExecutor — 开平仓幂等执行。

trace_id 用 SHA256(decision_id:symbol:action) 作为幂等键, 写入
orders.trace_id (UNIQUE)。重复调用返回已存在的订单, 不重复下单。

订单状态机:
  PENDING → PARTIALLY_FILLED → FILLED
         ↘ CANCELLED
         ↘ FAILED
交易所 NEW / PARTIALLY_FILLED 记为挂单, 不虚增持仓; 仅按实际成交量 upsert 持仓。
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.enums import MarketType, OrderStatus, PositionStatus
from src.core.exchange.adapter import ExchangeAdapter
from src.core.exchange.retry import (
    ExchangeTemporarilyUnavailable,
    PermanentExchangeError,
)
from src.core.exchange.types import OrderRequest, OrderResult
from src.models.order import Order
from src.models.position import Position
from src.models.trade import Trade
from src.services.events.contracts import (
    OrderFailed,
    OrderFilled,
    OrderSubmitted,
    PositionClosed,
    PositionOpened,
    TradeClosed,
)
from src.services.events.outbox import OutboxWriter
from src.services.execution.futures_risk import estimate_liquidation_price, is_futures
from src.services.execution.protective_stop_loss import (
    ProtectiveStopLossService,
    is_protective_sl_order,
)
from src.services.strategy.proposal import DecisionProposal
from src.utils.datetime import ensure_aware

logger = logging.getLogger(__name__)


from src.core.trace.trace_id import generate_trace_id as make_trace_id  # noqa: E402, F401

_EXCHANGE_TO_LOCAL = {
    "NEW": OrderStatus.PENDING.value,
    "PARTIALLY_FILLED": OrderStatus.PARTIALLY_FILLED.value,
    "FILLED": OrderStatus.FILLED.value,
    "CANCELED": OrderStatus.CANCELLED.value,
    "CANCELLED": OrderStatus.CANCELLED.value,
    "REJECTED": OrderStatus.FAILED.value,
    "EXPIRED": OrderStatus.FAILED.value,
}


def map_exchange_status(status: str, filled_quantity: float, requested: float) -> str:
    mapped = _EXCHANGE_TO_LOCAL.get(status, OrderStatus.PENDING.value)
    if mapped == OrderStatus.PENDING.value and filled_quantity > 0:
        if filled_quantity + 1e-12 >= requested:
            return OrderStatus.FILLED.value
        return OrderStatus.PARTIALLY_FILLED.value
    return mapped


class OrderExecutor:
    def __init__(
        self,
        session: Session,
        adapter: ExchangeAdapter,
        outbox: Optional[OutboxWriter] = None,
    ):
        self._session = session
        self._adapter = adapter
        self._outbox = outbox

    def open_long(
        self,
        *,
        proposal: DecisionProposal,
        decision_id: int,
        account_id: int,
        trading_mode: str,
        available_usdt: float,
        current_price: float,
    ) -> tuple[Order, Position | None] | None:
        """根据 proposal 开多仓。失败返回 None (内部已写 OrderFailed)。挂单时 Position 为 None。"""
        trace_id = make_trace_id(decision_id, proposal.symbol, "OPEN_LONG")
        existing = self._session.execute(select(Order).where(Order.trace_id == trace_id)).scalars().first()
        if existing is not None:
            pos = self._session.get(Position, existing.position_id) if existing.position_id else None
            return existing, pos

        size_pct = float(proposal.position_size_pct or 0.10)
        notional = available_usdt * size_pct
        if current_price <= 0 or notional <= 0:
            return None
        quantity = round(notional / current_price, 8)
        return self._execute_open(
            proposal=proposal, quantity=quantity, trace_id=trace_id,
            decision_id=decision_id, account_id=account_id,
            trading_mode=trading_mode, current_price=current_price,
            side="BUY", position_side="LONG", intent="OPEN_LONG",
        )

    def open_short(
        self,
        *,
        proposal: DecisionProposal,
        decision_id: int,
        account_id: int,
        trading_mode: str,
        available_usdt: float,
        current_price: float,
        quantity: float | None = None,
    ) -> tuple[Order, Position | None] | None:
        trace_id = make_trace_id(decision_id, proposal.symbol, "OPEN_SHORT")
        existing = self._session.execute(select(Order).where(Order.trace_id == trace_id)).scalars().first()
        if existing is not None:
            pos = self._session.get(Position, existing.position_id) if existing.position_id else None
            return existing, pos
        if quantity is None:
            size_pct = float(proposal.position_size_pct or 0.10)
            notional = available_usdt * size_pct
            if current_price <= 0 or notional <= 0:
                return None
            quantity = round(notional / current_price, 8)
        return self._execute_open(
            proposal=proposal, quantity=quantity, trace_id=trace_id,
            decision_id=decision_id, account_id=account_id,
            trading_mode=trading_mode, current_price=current_price,
            side="SELL", position_side="SHORT", intent="OPEN_SHORT",
        )

    def manual_open(
        self,
        *,
        proposal: DecisionProposal,
        quantity: float,
        trace_id: str,
        account_id: int,
        trading_mode: str,
        current_price: float,
        side: str = "BUY",
        position_side: str = "LONG",
        intent: str = "OPEN_LONG",
        reduce_only: bool = False,
    ) -> tuple[Order, Position | None] | None:
        """手动开仓: 显式数量 + 外部幂等 trace_id, 无关联决策。"""
        existing = self._session.execute(select(Order).where(Order.trace_id == trace_id)).scalars().first()
        if existing is not None:
            pos = self._session.get(Position, existing.position_id) if existing.position_id else None
            return existing, pos
        if current_price <= 0 or quantity <= 0:
            return None
        return self._execute_open(
            proposal=proposal, quantity=round(quantity, 8), trace_id=trace_id,
            decision_id=None, account_id=account_id,
            trading_mode=trading_mode, current_price=current_price,
            side=side, position_side=position_side, intent=intent, reduce_only=reduce_only,
        )

    def _execute_open(
        self,
        *,
        proposal: DecisionProposal,
        quantity: float,
        trace_id: str,
        decision_id: int | None,
        account_id: int,
        trading_mode: str,
        current_price: float,
        side: str,
        position_side: str,
        intent: str,
        reduce_only: bool = False,
    ) -> tuple[Order, Position | None] | None:
        market_type = proposal.market_type or MarketType.SPOT.value
        if is_futures(market_type):
            try:
                proposal.leverage = self._resolve_futures_leverage(proposal, account_id=account_id)
            except Exception as e:
                logger.error("resolve futures leverage failed symbol=%s: %s", proposal.symbol, e)
                return None

        request = OrderRequest(
            symbol=proposal.symbol,
            side=side,  # type: ignore[arg-type]
            order_type=proposal.entry_type or "MARKET",
            quantity=quantity,
            price=proposal.entry_price if proposal.entry_type == "LIMIT" else None,
            client_order_id=trace_id[:36],
            market_type=market_type,  # type: ignore[arg-type]
            reduce_only=reduce_only,
            position_side=position_side,  # type: ignore[arg-type]
            leverage=proposal.leverage,
            margin_mode=proposal.margin_mode,  # type: ignore[arg-type]
        )

        order_row = Order(
            account_id=account_id,
            trading_mode=trading_mode,
            trace_id=trace_id,
            symbol=proposal.symbol,
            side=side,
            order_type=request.order_type,
            quantity=quantity,
            price=request.price,
            status=OrderStatus.PENDING.value,
            ai_decision_id=decision_id,
            submitted_at=datetime.now(tz=timezone.utc),
            market_type=market_type,
            asset_class=proposal.asset_class,
            position_side=position_side,
            reduce_only=reduce_only,
            intent=intent,
            leverage=float(proposal.leverage) if is_futures(market_type) and proposal.leverage else None,
            stop_loss=proposal.stop_loss,
            take_profit=proposal.take_profit,
            parameter_version_id=self._decision_parameter_version_id(decision_id),
        )
        self._session.add(order_row)
        self._session.flush()

        if is_futures(market_type):
            try:
                self._prepare_futures(proposal)
            except Exception as e:
                order_row.status = OrderStatus.FAILED.value
                order_row.error_message = f"futures_setup_failed:{e}"[:500]
                self._session.flush()
                self._publish_outbox(
                    aggregate_id=order_row.id, account_id=account_id,
                    trading_mode=trading_mode, trace_id=trace_id,
                    event=OrderFailed(order_id=order_row.id, reason=str(e)[:200]),
                    aggregate_type="order",
                )
                logger.error("futures setup failed for trace_id=%s: %s", trace_id, e)
                return None

        try:
            result = self._adapter.submit_order(request)
        except (ExchangeTemporarilyUnavailable, PermanentExchangeError) as e:
            order_row.status = OrderStatus.FAILED.value
            order_row.error_message = str(e)[:500]
            self._session.flush()
            self._publish_outbox(
                aggregate_id=order_row.id, account_id=account_id,
                trading_mode=trading_mode, trace_id=trace_id,
                event=OrderFailed(order_id=order_row.id, reason=str(e)[:200]),
                aggregate_type="order",
            )
            logger.error("submit_order failed for trace_id=%s: %s", trace_id, e)
            return None

        self._apply_exchange_result(order_row, result, current_price=current_price)
        self._publish_outbox(
            aggregate_id=order_row.id, account_id=account_id, trading_mode=trading_mode,
            trace_id=trace_id, aggregate_type="order",
            event=OrderSubmitted(
                order_id=order_row.id, symbol=proposal.symbol,
                side=side, order_type=request.order_type,
                quantity=quantity, price=request.price, trace_id=trace_id,
            ),
        )

        position = None
        filled_qty = float(order_row.filled_quantity or 0)
        if filled_qty > 0:
            if proposal.stop_loss is None or float(proposal.stop_loss) <= 0:
                logger.error("filled open without valid stop_loss, skip position upsert trace_id=%s", trace_id)
                return order_row, None
            position = self._upsert_open_position(
                order_row=order_row, proposal=proposal, filled_qty=filled_qty,
                fill_price=float(order_row.avg_fill_price or current_price),
                account_id=account_id, trading_mode=trading_mode,
                decision_id=decision_id, position_side=position_side, trace_id=trace_id,
            )
        return order_row, position

    def close_long(
        self,
        *,
        position: Position,
        reason: str,
        decision_id: int | None,
        account_id: int,
        trading_mode: str,
        trace_id: str | None = None,
        quantity: float | None = None,
    ) -> Trade | None:
        return self.close_position(
            position=position, reason=reason, decision_id=decision_id,
            account_id=account_id, trading_mode=trading_mode,
            trace_id=trace_id, quantity=quantity,
        )

    def close_position(
        self,
        *,
        position: Position,
        reason: str,
        decision_id: int | None,
        account_id: int,
        trading_mode: str,
        trace_id: str | None = None,
        quantity: float | None = None,
        skip_sl_hooks: bool = False,
    ) -> Trade | None:
        """市价平仓 (支持部分平仓)。返回写入的 Trade 记录, 失败或未成交返回 None。"""
        from src.services.execution.protective_stop_loss import ProtectiveStopLossService

        if position.status != PositionStatus.OPEN.value:
            return None
        sl_svc = ProtectiveStopLossService(self._session, self._adapter)
        market_type_early = position.market_type or MarketType.SPOT.value
        if not skip_sl_hooks and market_type_early == MarketType.SPOT.value:
            sl_svc.prepare_spot_close(position)
            if position.status != PositionStatus.OPEN.value:
                return (
                    self._session.query(Trade)
                    .filter(Trade.position_id == position.id)
                    .order_by(Trade.id.desc())
                    .first()
                )

        side_label = position.position_side or position.side or "LONG"
        close_side = "SELL" if side_label == "LONG" else "BUY"
        intent = "CLOSE_LONG" if side_label == "LONG" else "CLOSE_SHORT"
        qty = float(quantity if quantity is not None else position.quantity)
        if qty <= 0:
            return None
        action_key = f"{intent}_{position.id}_{qty}"
        trace_id = trace_id or make_trace_id(decision_id or 0, position.symbol, action_key)

        existing = self._session.execute(select(Order).where(Order.trace_id == trace_id)).scalars().first()
        if existing is not None:
            return None

        market_type = position.market_type or MarketType.SPOT.value
        request = OrderRequest(
            symbol=position.symbol, side=close_side, order_type="MARKET",  # type: ignore[arg-type]
            quantity=qty, client_order_id=trace_id[:36],
            market_type=market_type,  # type: ignore[arg-type]
            reduce_only=is_futures(market_type),
            position_side=side_label,  # type: ignore[arg-type]
        )
        order_row = Order(
            account_id=account_id, trading_mode=trading_mode,
            trace_id=trace_id,
            symbol=position.symbol, side=close_side, order_type="MARKET",
            quantity=qty,
            status=OrderStatus.PENDING.value,
            position_id=position.id,
            ai_decision_id=decision_id,
            submitted_at=datetime.now(tz=timezone.utc),
            market_type=market_type,
            asset_class=position.asset_class,
            position_side=side_label,
            reduce_only=is_futures(market_type),
            intent=intent if quantity is None or abs(qty - float(position.quantity)) < 1e-12 else "REDUCE",
            leverage=position.leverage,
            parameter_version_id=position.parameter_version_id,
        )
        self._session.add(order_row)
        self._session.flush()

        try:
            result = self._adapter.submit_order(request)
        except (ExchangeTemporarilyUnavailable, PermanentExchangeError) as e:
            order_row.status = OrderStatus.FAILED.value
            order_row.error_message = str(e)[:500]
            self._session.flush()
            self._publish_outbox(
                aggregate_id=order_row.id, account_id=account_id,
                trading_mode=trading_mode, trace_id=trace_id, aggregate_type="order",
                event=OrderFailed(order_id=order_row.id, reason=str(e)[:200]),
            )
            if not skip_sl_hooks:
                sl_svc.after_close_attempt(position, fully_closed=False, close_failed=True)
            return None

        fallback_price = float(position.current_price or position.entry_price)
        self._apply_exchange_result(order_row, result, current_price=fallback_price)
        filled_qty = float(order_row.filled_quantity or 0)
        if filled_qty <= 0:
            if not skip_sl_hooks:
                sl_svc.after_close_attempt(position, fully_closed=False, close_failed=True)
            return None

        trade = self._apply_close_fill(
            position=position, order_row=order_row, filled_qty=filled_qty,
            exit_price=float(order_row.avg_fill_price or fallback_price),
            reason=reason, decision_id=decision_id, account_id=account_id,
            trading_mode=trading_mode, trace_id=trace_id,
        )
        if not skip_sl_hooks:
            fully = position.status != PositionStatus.OPEN.value
            sl_svc.after_close_attempt(position, fully_closed=fully, close_failed=not fully)
        return trade

    def reconcile_open_orders(self, *, trading_mode: str, account_id: int = 1) -> int:
        """同步当前 trading_mode 下未完成订单, 按实际成交更新持仓。"""
        rows = self._session.execute(
            select(Order).where(
                Order.account_id == account_id,
                Order.trading_mode == trading_mode,
                Order.status.in_([OrderStatus.PENDING.value, OrderStatus.PARTIALLY_FILLED.value]),
            )
        ).scalars().all()
        updated = 0
        for order_row in rows:
            if not order_row.binance_order_id:
                continue
            try:
                result = self._adapter.get_order(
                    order_row.symbol, order_row.binance_order_id,
                    market_type=order_row.market_type or "SPOT",
                )
            except TypeError:
                result = self._adapter.get_order(order_row.symbol, order_row.binance_order_id)
            except Exception:
                logger.exception("reconcile get_order failed order_id=%s", order_row.id)
                continue
            if is_protective_sl_order(order_row):
                ProtectiveStopLossService(self._session, self._adapter).settle_protective_order(order_row, result)
                self._apply_exchange_result(order_row, result, current_price=float(order_row.avg_fill_price or order_row.price or 0))
                updated += 1
                continue
            prev_filled = float(order_row.filled_quantity or 0)
            self._apply_exchange_result(order_row, result, current_price=float(order_row.avg_fill_price or order_row.price or 0))
            fill_price = float(order_row.avg_fill_price or order_row.price or 0)
            new_filled = float(order_row.filled_quantity or 0)
            delta = new_filled - prev_filled
            is_close = (
                order_row.intent in {"CLOSE_LONG", "CLOSE_SHORT", "REDUCE"}
                or bool(order_row.reduce_only)
            )
            if delta > 0 and is_close:
                position = self._session.get(Position, order_row.position_id) if order_row.position_id else None
                if position is None or position.trading_mode != trading_mode or position.status != PositionStatus.OPEN.value:
                    logger.error("reconcile close fill missing open position order_id=%s", order_row.id)
                    updated += 1
                    continue
                exit_price = float(order_row.avg_fill_price or fill_price or position.current_price or position.entry_price)
                self._apply_close_fill(
                    position=position, order_row=order_row, filled_qty=delta,
                    exit_price=exit_price, reason=order_row.intent or "reconcile_close",
                    decision_id=order_row.ai_decision_id, account_id=account_id,
                    trading_mode=trading_mode, trace_id=order_row.trace_id,
                )
            elif delta > 0 and order_row.intent in {"OPEN_LONG", "OPEN_SHORT", None} and order_row.side in {"BUY", "SELL"}:
                if order_row.intent in {None, "OPEN_LONG", "OPEN_SHORT"} and not order_row.reduce_only:
                    sl = float(order_row.stop_loss) if order_row.stop_loss is not None else None
                    if sl is None or sl <= 0:
                        logger.error("reconcile fill missing stop_loss, skip position upsert order_id=%s", order_row.id)
                        updated += 1
                        continue
                    if fill_price <= 0:
                        logger.error("reconcile fill missing price, skip position upsert order_id=%s", order_row.id)
                        updated += 1
                        continue
                    proposal = DecisionProposal(
                        account_id=account_id, symbol=order_row.symbol, timeframe="reconcile",
                        action="OPEN_LONG" if (order_row.position_side or "LONG") == "LONG" else "OPEN_SHORT",
                        confidence=1.0, strategy_mode="manual", source="manual",
                        stop_loss=sl,
                        take_profit=float(order_row.take_profit) if order_row.take_profit is not None else None,
                        market_type=order_row.market_type, asset_class=order_row.asset_class,
                        leverage=float(order_row.leverage) if order_row.leverage else None,
                    )
                    self._upsert_open_position(
                        order_row=order_row, proposal=proposal, filled_qty=new_filled,
                        fill_price=fill_price,
                        account_id=account_id, trading_mode=trading_mode,
                        decision_id=order_row.ai_decision_id,
                        position_side=order_row.position_side or "LONG",
                        trace_id=order_row.trace_id,
                    )
            updated += 1
        return updated

    def _resolve_futures_leverage(self, proposal: DecisionProposal, *, account_id: int) -> float:
        from src.cruds.account_entity_crud import risk_profile_crud
        from src.models.symbol_config import SymbolConfig
        from src.services.execution.futures_risk import default_leverage, effective_max_leverage

        profile = risk_profile_crud.find_active(self._session, account_id=account_id)
        if profile is None:
            raise RuntimeError("missing active risk_profile for futures leverage")
        asset_class = proposal.asset_class
        cfg = self._session.execute(
            select(SymbolConfig).where(
                SymbolConfig.symbol == proposal.symbol,
                SymbolConfig.market_type == (proposal.market_type or "USDM_PERP"),
            )
        ).scalars().first()
        if not asset_class and cfg is not None:
            asset_class = cfg.asset_class
        leverage = float(proposal.leverage) if proposal.leverage is not None else float(default_leverage(profile, asset_class))
        exchange_cap = self._adapter.get_leverage_bracket_cap(proposal.symbol)
        if exchange_cap is None:
            raise RuntimeError("exchange leverage bracket unavailable")
        override = float(cfg.max_leverage_override) if cfg is not None and cfg.max_leverage_override else None
        cap = effective_max_leverage(profile=profile, asset_class=asset_class, exchange_cap=exchange_cap, symbol_override=override)
        if leverage < 1 or leverage > cap:
            raise RuntimeError(f"leverage {leverage} exceeds cap {cap}")
        return leverage

    def _prepare_futures(self, proposal: DecisionProposal) -> None:
        if proposal.leverage is None:
            raise RuntimeError("futures leverage unresolved")
        leverage = int(proposal.leverage)
        margin_mode = proposal.margin_mode or "ISOLATED"
        try:
            self._adapter.set_margin_mode(proposal.symbol, margin_mode)
        except Exception as e:
            if "No need to change margin type" in str(e) or "-4046" in str(e):
                pass
            else:
                raise RuntimeError(f"set_margin_mode failed: {e}") from e
        try:
            self._adapter.set_leverage(proposal.symbol, leverage)
        except Exception as e:
            raise RuntimeError(f"set_leverage failed: {e}") from e

    def _apply_exchange_result(self, order_row: Order, result: OrderResult, *, current_price: float) -> None:
        order_row.binance_order_id = result.exchange_order_id
        filled = float(result.filled_quantity or 0)
        order_row.filled_quantity = filled
        order_row.avg_fill_price = result.avg_fill_price
        order_row.status = map_exchange_status(result.status, filled, float(order_row.quantity))
        if order_row.status == OrderStatus.FILLED.value:
            order_row.filled_at = datetime.now(tz=timezone.utc)
            if order_row.avg_fill_price is None:
                order_row.avg_fill_price = current_price
        self._session.flush()
        if order_row.status == OrderStatus.FILLED.value:
            self._publish_outbox(
                aggregate_id=order_row.id, account_id=order_row.account_id,
                trading_mode=order_row.trading_mode, trace_id=order_row.trace_id, aggregate_type="order",
                event=OrderFilled(
                    order_id=order_row.id, symbol=order_row.symbol,
                    filled_quantity=filled,
                    avg_fill_price=float(order_row.avg_fill_price or current_price),
                ),
            )

    def _upsert_open_position(
        self,
        *,
        order_row: Order,
        proposal: DecisionProposal,
        filled_qty: float,
        fill_price: float,
        account_id: int,
        trading_mode: str,
        decision_id: int | None,
        position_side: str,
        trace_id: str,
    ) -> Position:
        existing = None
        if order_row.position_id:
            existing = self._session.get(Position, order_row.position_id)
        if existing is None:
            existing = self._session.execute(
                select(Position).where(
                    Position.account_id == account_id,
                    Position.trading_mode == trading_mode,
                    Position.symbol == order_row.symbol,
                    Position.market_type == (order_row.market_type or "SPOT"),
                    Position.status == PositionStatus.OPEN.value,
                )
            ).scalars().first()

        market_type = order_row.market_type or MarketType.SPOT.value
        leverage = float(order_row.leverage) if order_row.leverage else None
        liq = None
        margin = None
        if is_futures(market_type) and leverage:
            liq = estimate_liquidation_price(entry=fill_price, leverage=leverage, side=position_side)
            margin = (filled_qty * fill_price) / leverage

        created = False
        if existing is None:
            existing = Position(
                account_id=account_id,
                trading_mode=trading_mode,
                symbol=order_row.symbol,
                status=PositionStatus.OPEN.value,
                side=position_side,
                quantity=filled_qty,
                entry_price=fill_price,
                stop_loss=float(proposal.stop_loss),
                take_profit=proposal.take_profit,
                current_price=fill_price,
                opened_at=datetime.now(tz=timezone.utc),
                ai_decision_id=decision_id,
                market_type=market_type,
                asset_class=order_row.asset_class or proposal.asset_class,
                leverage=leverage,
                margin_mode=(proposal.margin_mode or "ISOLATED") if is_futures(market_type) else None,
                margin_usdt=margin,
                liquidation_price=liq,
                position_side=position_side,
                mark_price=fill_price if is_futures(market_type) else None,
                parameter_version_id=order_row.parameter_version_id,
                price_updated_at=datetime.now(tz=timezone.utc),
                sl_protection_status="PENDING",
            )
            self._session.add(existing)
            self._session.flush()
            created = True
        else:
            old_qty = float(existing.quantity)
            # 同一开仓订单的累计成交量直接覆盖为 filled_qty; 加仓场景取较大累计
            if order_row.position_id == existing.id or order_row.intent in {"OPEN_LONG", "OPEN_SHORT"}:
                existing.quantity = filled_qty if order_row.position_id in {None, existing.id} else old_qty + (filled_qty - old_qty)
                if order_row.position_id is None:
                    existing.quantity = filled_qty
            existing.entry_price = fill_price
            existing.current_price = fill_price
            if margin is not None:
                existing.margin_usdt = (float(existing.quantity) * fill_price) / (leverage or 1)
            if liq is not None:
                existing.liquidation_price = liq
            self._session.flush()

        order_row.position_id = existing.id
        existing.price_updated_at = datetime.now(tz=timezone.utc)
        self._session.flush()
        try:
            from src.services.execution.protective_stop_loss import ProtectiveStopLossService
            ProtectiveStopLossService(self._session, self._adapter).ensure_stop_loss(existing, replace=not created)
        except Exception:
            logger.exception("ensure_stop_loss failed position_id=%s", existing.id)
            existing.sl_protection_status = "UNPROTECTED"
            self._session.flush()
        if created:
            self._publish_outbox(
                aggregate_id=existing.id, account_id=account_id,
                trading_mode=trading_mode, trace_id=trace_id, aggregate_type="position",
                event=PositionOpened(
                    position_id=existing.id, symbol=existing.symbol,
                    quantity=float(existing.quantity),
                    entry_price=float(existing.entry_price),
                    stop_loss=float(existing.stop_loss),
                    take_profit=float(existing.take_profit) if existing.take_profit else None,
                ),
            )
        return existing

    def _apply_close_fill(
        self,
        *,
        position: Position,
        order_row: Order,
        filled_qty: float,
        exit_price: float,
        reason: str,
        decision_id: int | None,
        account_id: int,
        trading_mode: str,
        trace_id: str,
    ) -> Trade:
        remaining = float(position.quantity) - filled_qty
        fully_closed = remaining <= 1e-12
        if fully_closed:
            position.status = PositionStatus.CLOSED.value
            position.closed_at = datetime.now(tz=timezone.utc)
            position.quantity = 0
            position.close_state = None
        else:
            position.quantity = remaining
            if position.leverage:
                position.margin_usdt = (remaining * float(position.entry_price)) / float(position.leverage)
        position.current_price = exit_price
        self._session.flush()

        entry = float(position.entry_price)
        side_label = position.position_side or position.side or "LONG"
        if side_label == "SHORT":
            pnl = (entry - exit_price) * filled_qty
            pnl_pct = (entry - exit_price) / entry if entry > 0 else 0.0
        else:
            pnl = (exit_price - entry) * filled_qty
            pnl_pct = (exit_price - entry) / entry if entry > 0 else 0.0
        opened_at = ensure_aware(position.opened_at)
        closed_at = datetime.now(tz=timezone.utc)
        holding_seconds = int((closed_at - opened_at).total_seconds()) if opened_at else 0

        trade = Trade(
            account_id=account_id, trading_mode=trading_mode,
            position_id=position.id, symbol=position.symbol, side=side_label,
            quantity=filled_qty, entry_price=entry, exit_price=exit_price,
            pnl=pnl, pnl_pct=pnl_pct, exit_reason=reason if fully_closed else "partial",
            opened_at=opened_at, closed_at=closed_at,
            holding_seconds=holding_seconds,
            ai_decision_id=decision_id,
            close_order_id=order_row.id,
            market_type=position.market_type or "SPOT",
            asset_class=position.asset_class,
            position_side=side_label,
            leverage=position.leverage,
            parameter_version_id=position.parameter_version_id,
            funding_pnl=self._funding_pnl_for(position) if (position.market_type or "SPOT") != "SPOT" else None,
        )
        self._session.add(trade)
        self._session.flush()
        if fully_closed:
            from src.services.lab.learning_recorder import LearningRecorder

            LearningRecorder(self._session).record_closed_trade(trade)

        if fully_closed:
            self._publish_outbox(
                aggregate_id=position.id, account_id=account_id,
                trading_mode=trading_mode, trace_id=trace_id, aggregate_type="position",
                event=PositionClosed(
                    position_id=position.id, exit_price=exit_price,
                    exit_reason=reason,
                ),
            )
        self._publish_outbox(
            aggregate_id=trade.id, account_id=account_id,
            trading_mode=trading_mode, trace_id=trace_id, aggregate_type="trade",
            event=TradeClosed(
                trade_id=trade.id, symbol=position.symbol,
                pnl=pnl, pnl_pct=pnl_pct, exit_reason=trade.exit_reason,
            ),
        )
        return trade

    def _funding_pnl_for(self, position: Position) -> float:
        from src.models.funding_payment import FundingPayment

        stmt = (
            select(FundingPayment)
            .where(FundingPayment.trading_mode == position.trading_mode)
            .where(FundingPayment.position_id == position.id)
        )
        rows = list(self._session.execute(stmt).scalars())
        return float(sum(float(r.payment_usdt or 0) for r in rows))

    def _decision_parameter_version_id(self, decision_id: int | None) -> int | None:
        if not decision_id:
            return None
        from src.models.decision import AIDecision

        decision = self._session.get(AIDecision, decision_id)
        return decision.parameter_version_id if decision is not None else None

    def _publish_outbox(
        self, *, aggregate_id, account_id, trading_mode, trace_id,
        event, aggregate_type: str,
    ) -> None:
        if self._outbox is None:
            return
        self._outbox.record(
            self._session,
            aggregate_type=aggregate_type, aggregate_id=aggregate_id,
            event=event,
            account_id=account_id, trading_mode=trading_mode, trace_id=trace_id,
        )
