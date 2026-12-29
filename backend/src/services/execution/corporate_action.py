"""停牌 / 拆股 / 下架自动平仓。失败则 pending_close, 不得记为已平仓。"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.enums import CorporateAction, OrderStatus, PositionStatus, SymbolStatus
from src.core.exchange.adapter import ExchangeAdapter
from src.models.audit_log import AuditLog
from src.models.order import Order
from src.models.position import Position
from src.models.risk_event import RiskEvent
from src.models.symbol_config import SymbolConfig
from src.services.events.outbox import OutboxWriter
from src.services.execution.order_cancel import OrderCancelService
from src.services.execution.order_executor import OrderExecutor

logger = logging.getLogger(__name__)

TRIGGER_ACTIONS = {CorporateAction.SUSPENSION.value, CorporateAction.SPLIT.value, CorporateAction.DELIST.value}
TRIGGER_STATUS = {
    SymbolStatus.HALT.value: CorporateAction.SUSPENSION.value,
    SymbolStatus.CORPORATE_ACTION.value: CorporateAction.SPLIT.value,
    SymbolStatus.DELISTING.value: CorporateAction.DELIST.value,
}


class CorporateActionService:
    def __init__(self, session: Session, adapter: ExchangeAdapter, outbox: OutboxWriter | None = None):
        self._session = session
        self._adapter = adapter
        self._outbox = outbox

    def run_once(self, *, trading_mode: str, account_id: int = 1) -> dict:
        configs = self._session.execute(select(SymbolConfig)).scalars().all()
        triggered = []
        for cfg in configs:
            reason = None
            if (cfg.corporate_action or "NONE") in TRIGGER_ACTIONS:
                reason = cfg.corporate_action
            elif (cfg.status or "") in TRIGGER_STATUS:
                reason = TRIGGER_STATUS[cfg.status]
            if reason is None:
                continue
            triggered.append(self._handle_symbol(cfg, reason=reason, trading_mode=trading_mode, account_id=account_id))
        # 待平仓重试
        pending = self._session.execute(
            select(Position).where(
                Position.account_id == account_id,
                Position.trading_mode == trading_mode,
                Position.status == PositionStatus.OPEN.value,
                Position.close_state == "pending_close",
            )
        ).scalars().all()
        retried = []
        executor = OrderExecutor(self._session, self._adapter, outbox=self._outbox)
        for pos in pending:
            trade = executor.close_position(
                position=pos, reason=f"auto_close_retry:{pos.close_reason}",
                decision_id=None, account_id=account_id, trading_mode=trading_mode,
            )
            if trade is None or pos.status != PositionStatus.CLOSED.value:
                pos.close_state = "pending_close"
                self._alert(account_id, trading_mode, pos, "pending_close_retry_failed")
                retried.append({"position_id": pos.id, "status": "pending_close"})
            else:
                retried.append({"position_id": pos.id, "status": "closed"})
        self._session.flush()
        return {"triggered": triggered, "retried": retried}

    def _handle_symbol(self, cfg: SymbolConfig, *, reason: str, trading_mode: str, account_id: int) -> dict:
        positions = self._session.execute(
            select(Position).where(
                Position.account_id == account_id,
                Position.trading_mode == trading_mode,
                Position.symbol == cfg.symbol,
                Position.market_type == (cfg.market_type or "SPOT"),
                Position.status == PositionStatus.OPEN.value,
            )
        ).scalars().all()
        cancel_results = self._cancel_open_orders(cfg, trading_mode=trading_mode, account_id=account_id)
        executor = OrderExecutor(self._session, self._adapter, outbox=self._outbox)
        results = []
        for pos in positions:
            trade = None
            try:
                trade = executor.close_position(
                    position=pos, reason=f"corporate_action:{reason}",
                    decision_id=None, account_id=account_id, trading_mode=trading_mode,
                )
            except Exception:
                logger.exception("auto close failed position_id=%s", pos.id)
            if trade is None or pos.status != PositionStatus.CLOSED.value:
                pos.close_state = "pending_close"
                pos.close_reason = reason
                self._alert(account_id, trading_mode, pos, f"auto_close_failed:{reason}")
                results.append({"position_id": pos.id, "status": "pending_close", "reason": reason})
            else:
                pos.close_reason = reason
                results.append({"position_id": pos.id, "status": "closed", "reason": reason, "qty": float(trade.quantity)})
        self._session.add(AuditLog(
            account_id=account_id, user_id=None,
            action="corporate_action_auto_close", resource_type="symbol_config",
            resource_id=str(cfg.id),
            after_json={
                "symbol": cfg.symbol, "market_type": cfg.market_type, "reason": reason,
                "results": results, "cancel_orders": cancel_results,
            },
        ))
        self._session.flush()
        return {"symbol": cfg.symbol, "reason": reason, "results": results, "cancel_orders": cancel_results}

    def _cancel_open_orders(self, cfg: SymbolConfig, *, trading_mode: str, account_id: int) -> dict:
        orders = self._session.execute(
            select(Order).where(
                Order.account_id == account_id,
                Order.trading_mode == trading_mode,
                Order.symbol == cfg.symbol,
                Order.market_type == (cfg.market_type or "SPOT"),
                Order.status.in_([OrderStatus.PENDING.value, OrderStatus.PARTIALLY_FILLED.value]),
            )
        ).scalars().all()
        ok: list[dict] = []
        failed: list[dict] = []
        svc = OrderCancelService(self._session, self._adapter)
        for order in orders:
            try:
                out = svc.cancel(
                    order_id=order.id, trading_mode=trading_mode, operator_user_id=0,
                    confirmation="CANCEL ORDER", reason=f"corporate_action:{cfg.corporate_action or cfg.status}",
                    account_id=account_id,
                )
                ok.append(out)
            except Exception as exc:
                failed.append({"order_id": order.id, "reason": str(exc)})
        return {"ok": ok, "failed": failed}

    def _alert(self, account_id: int, trading_mode: str, pos: Position, description: str) -> None:
        self._session.add(RiskEvent(
            account_id=account_id, trading_mode=trading_mode,
            event_type="PENDING_CLOSE", symbol=pos.symbol,
            triggered_at=datetime.now(timezone.utc),
            description=description, resolved=False, position_id=pos.id,
        ))
        logger.warning("pending_close alert position_id=%s symbol=%s desc=%s", pos.id, pos.symbol, description)
