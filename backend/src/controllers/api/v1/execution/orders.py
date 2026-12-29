"""Orders — /api/orders 手动下单域 (handoff P2 §3.2)。

权限口径 (P4 RBAC): 手动下单/预检 = require_permission("trade.manual_order")
→ owner/admin/trader 可用, viewer 403。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.response.response_schema import Response
from src.configs.app_configs import get_settings
from src.controllers.dependencies import get_adapter, get_current_user
from src.db.session import get_db
from src.schemas.execution_read import (
    OrderCancelCreate,
    OrderCancelOut,
    OrderListItemRead,
    OrderPlacedOut,
    PrecheckOut,
)
from src.schemas.manual_order import ManualOrderCreate
from src.services.events.outbox import OutboxWriter
from src.services.execution.manual_trade import ManualTradeService
from src.services.execution.order_cancel import OrderCancelService
from src.services.execution.scope_guard import require_market_type
from src.services.system.permissions import require_permission

router = APIRouter(prefix="/api/orders", tags=["orders"])


def _trading_mode() -> str:
    settings = get_settings()
    mode = settings.TRADING_MODE
    return mode.value if hasattr(mode, "value") else mode


@router.post("/precheck", response_model=Response[PrecheckOut])
@api_response()
def precheck_order(
    body: ManualOrderCreate,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("trade.manual_order")),
    adapter=Depends(get_adapter),
):
    """守卫预检: 逐项 PASS/FAIL + 总判定 (只读, 下单时服务端会再跑一遍)。"""
    require_market_type(body.market_type)
    return ManualTradeService(db, adapter).precheck(
        body=body, trading_mode=_trading_mode(),
    ).to_dict()


@router.post("", response_model=Response[OrderPlacedOut])
@api_response()
def place_order(
    body: ManualOrderCreate,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("trade.manual_order")),
    adapter=Depends(get_adapter),
):
    """手动下单: 服务端重跑守卫, HALTED 仅接受 reduce-only 平仓, 幂等 + 审计。"""
    require_market_type(body.market_type)
    return ManualTradeService(db, adapter, outbox=OutboxWriter()).place_order(
        body=body, trading_mode=_trading_mode(),
        operator_user_id=current_admin.id,
    )


@router.get("", response_model=Response[list[OrderListItemRead]])
@api_response()
def list_orders(
    limit: int = Query(default=50, ge=1, le=500),
    market_type: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """订单列表 (联调缺口#3): 近 N 条, 新的在前 (要求登录)。"""
    from src.common.enums import MarketType
    from src.cruds.order_crud import order_crud

    if market_type is not None and market_type not in {m.value for m in MarketType}:
        from src.common.exception.errors import BusinessRuleException
        from src.common.response.response_code import ErrorCode
        raise BusinessRuleException("非法 market_type", ErrorCode.VALIDATION_ERROR)

    rows = order_crud.find_latest(db, trading_mode=_trading_mode(), limit=limit)
    if market_type:
        rows = [o for o in rows if (o.market_type or "SPOT") == market_type]
    if symbol:
        rows = [o for o in rows if o.symbol == symbol]
    return [
        {
            "id": o.id, "symbol": o.symbol, "side": o.side,
            "order_type": o.order_type, "status": o.status,
            "quantity": float(o.quantity),
            "price": float(o.price) if o.price is not None else None,
            "avg_fill_price": float(o.avg_fill_price) if o.avg_fill_price is not None else None,
            "trace_id": o.trace_id,
            "position_id": o.position_id,
            "ai_decision_id": o.ai_decision_id,
            "submitted_at": o.submitted_at.isoformat(),
            "filled_at": o.filled_at.isoformat() if o.filled_at else None,
            "market_type": o.market_type or "SPOT",
            "asset_class": o.asset_class,
            "position_side": o.position_side,
            "reduce_only": bool(o.reduce_only),
            "intent": o.intent,
            "leverage": float(o.leverage) if o.leverage is not None else None,
            "filled_quantity": float(o.filled_quantity or 0),
        }
        for o in rows
    ]


@router.post("/{order_id}/cancel", response_model=Response[OrderCancelOut])
@api_response()
def cancel_order(
    order_id: int,
    body: OrderCancelCreate,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("trade.manual_order")),
    adapter=Depends(get_adapter),
):
    result = OrderCancelService(db, adapter).cancel(
        order_id=order_id, trading_mode=_trading_mode(),
        operator_user_id=current_admin.id,
        confirmation=body.confirmation, reason=body.reason,
    )
    db.commit()
    return result
