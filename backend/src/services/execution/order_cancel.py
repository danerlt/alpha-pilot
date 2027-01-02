"""撤单服务 — POST /api/orders/{id}/cancel。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from src.common.enums import OrderStatus
from src.common.exception.errors import BusinessRuleException
from src.common.response.response_code import ErrorCode
from src.core.exchange.adapter import ExchangeAdapter
from src.models.audit_log import AuditLog
from src.models.order import Order
from src.services.execution.protective_stop_loss import (
    ProtectiveStopLossService,
    is_protective_sl_order,
)

CANCELLABLE = {OrderStatus.PENDING.value, OrderStatus.PARTIALLY_FILLED.value}


class OrderCancelService:
    def __init__(self, session: Session, adapter: ExchangeAdapter):
        self._session = session
        self._adapter = adapter

    def cancel(
        self,
        *,
        order_id: int,
        trading_mode: str,
        operator_user_id: int,
        confirmation: str,
        reason: str,
        account_id: int = 1,
    ) -> dict:
        if confirmation != "CANCEL ORDER":
            raise BusinessRuleException("撤单必须确认 confirmation='CANCEL ORDER'", ErrorCode.VALIDATION_ERROR)

        order = self._session.get(Order, order_id)
        if order is None or order.trading_mode != trading_mode or order.account_id != account_id:
            raise BusinessRuleException("订单不存在或不可撤销", ErrorCode.ORDER_NOT_CANCELLABLE)

        if order.status == OrderStatus.CANCELLED.value:
            return {
                "order_id": order.id, "status": order.status,
                "filled_quantity": float(order.filled_quantity or 0), "message": None,
            }
        if order.status == OrderStatus.FILLED.value:
            raise BusinessRuleException("订单已成交, 不可撤销", ErrorCode.ORDER_NOT_CANCELLABLE)
        if order.status not in CANCELLABLE:
            raise BusinessRuleException("订单不可撤销", ErrorCode.ORDER_NOT_CANCELLABLE)

        before = {"status": order.status, "filled_quantity": float(order.filled_quantity or 0)}
        if order.binance_order_id:
            try:
                result = self._adapter.cancel_order(
                    order.symbol, order.binance_order_id, market_type=order.market_type or "SPOT",
                )
            except TypeError:
                result = self._adapter.cancel_order(order.symbol, order.binance_order_id)
            if is_protective_sl_order(order):
                ProtectiveStopLossService(self._session, self._adapter).settle_protective_order(order, result)
            if result.status == "FILLED":
                raise BusinessRuleException("订单已成交, 不可撤销", ErrorCode.ORDER_NOT_CANCELLABLE)
            order.filled_quantity = result.filled_quantity
            if result.avg_fill_price is not None:
                order.avg_fill_price = result.avg_fill_price
        order.status = OrderStatus.CANCELLED.value
        self._session.flush()

        message = None
        if (order.order_type or "").upper() in {"STOP_LOSS", "TAKE_PROFIT", "STOP"}:
            message = "已撤销止损/止盈类条件单, 该持仓将失去对应保护"

        self._session.add(AuditLog(
            account_id=account_id, user_id=operator_user_id,
            action="cancel_order", resource_type="order", resource_id=str(order.id),
            before_json=before,
            after_json={"status": order.status, "reason": reason, "filled_quantity": float(order.filled_quantity or 0)},
        ))
        self._session.flush()
        return {
            "order_id": order.id,
            "status": "cancelled",
            "filled_quantity": float(order.filled_quantity or 0),
            "message": message,
        }
