"""TaskDispatcher — spec §4.9.1 前台 API 提任务 + scheduler 进程消费。

闭环:
  - enqueue: API 进程调用, 写 task_requests(PENDING) + LPUSH redis 队列
  - dispatch_loop: scheduler 进程主线程 BRPOP 消费, 路由到 handler
  - recover_orphans: scheduler 启动时把卡在 RUNNING 的标 FAILED (不重试, 人工 review);
    把超时仍 PENDING 的重新 LPUSH (从未执行过, 不违反"不自动重试"原则,
    mark_running CAS 保证即使队列里残留旧引用也不会重复执行)
  - 终态 (SUCCESS/FAILED) 写 task.status_changed outbox 事件 → EventShuttle → WS 实时层
"""
from __future__ import annotations

import json
import logging
import threading
from typing import Callable, Optional

from src.cruds.task_request_crud import task_request_crud
from src.services.events.contracts import TaskStatusChanged
from src.services.events.outbox import OutboxWriter

logger = logging.getLogger(__name__)

# Handler 注册表 (单进程内 dict)
HANDLERS: dict[str, Callable] = {}


def register_handler(task_type: str):
    """装饰器: 注册 handler(session, payload) -> None。"""
    def deco(fn: Callable):
        HANDLERS[task_type] = fn
        return fn
    return deco


class TaskDispatcher:
    def __init__(self, db_factory, redis_client, queue_key: str = "alphapilot:tasks"):
        """
        :param db_factory: 调用即返回新的 Session (例如 sessionmaker 或 lambda)。
        :param redis_client: redis-py 客户端 (需支持 lpush/brpop)。
        :param queue_key: Redis list key。
        """
        self._db_factory = db_factory
        self._redis = redis_client
        self._queue_key = queue_key
        self._outbox = OutboxWriter()

    def _record_status_event(
        self, session, task, status: str, error_message: str | None = None,
    ) -> None:
        """终态写 task.status_changed outbox 事件 (与状态变更同事务, 失败不阻断主流程)。"""
        try:
            self._outbox.record(
                session,
                aggregate_type="task_request",
                aggregate_id=task.id,
                event=TaskStatusChanged(
                    task_id=task.id, task_type=task.task_type,
                    status=status, error_message=error_message,
                ),
                account_id=int((task.payload or {}).get("account_id", 1)),
                trading_mode=task.trading_mode,
                trace_id=f"task:{task.id}",
            )
        except Exception:
            logger.exception("record task.status_changed failed for task %s", task.id)

    # ── enqueue (API 端) ──────────────────────────────────────────────
    def enqueue(self, task_type: str, payload: dict, trading_mode: str = "testnet") -> int:
        """写 PENDING 行 + LPUSH redis, 返回 task_id。"""
        with self._db_factory() as session:
            obj = task_request_crud.create_pending(
                session, task_type=task_type, payload=payload, trading_mode=trading_mode,
            )
            task_id = obj.id
            session.commit()
        self._redis.lpush(self._queue_key, json.dumps({"task_id": task_id}))
        logger.info("Task enqueued: id=%s type=%s", task_id, task_type)
        return task_id

    # ── dispatch_loop (scheduler 端) ─────────────────────────────────
    def dispatch_loop(self, stop_flag: threading.Event) -> None:
        logger.info("TaskDispatcher loop started (queue=%s)", self._queue_key)
        while not stop_flag.is_set():
            try:
                item = self._redis.brpop(self._queue_key, timeout=1)
            except Exception as exc:
                logger.exception("BRPOP failed: %s", exc)
                continue
            if item is None:
                continue
            # redis-py 返 (key, value) 字节或字符串
            _, raw = item
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            try:
                data = json.loads(raw)
                task_id = int(data["task_id"])
            except (ValueError, KeyError, TypeError) as exc:
                logger.exception("Bad queue payload %r: %s", raw, exc)
                continue
            self._handle_one(task_id)

    def _handle_one(self, task_id: int) -> None:
        with self._db_factory() as session:
            running = task_request_crud.mark_running(session, task_id)
            if running is None:
                session.rollback()
                logger.warning("Task %s not in PENDING, skip", task_id)
                return
            task_type = running.task_type
            payload = running.payload or {}
            session.commit()

        handler = HANDLERS.get(task_type)
        if handler is None:
            err = f"NoHandler:{task_type}"
            with self._db_factory() as session:
                obj = task_request_crud.mark_failed(session, task_id, error_message=err)
                self._record_status_event(session, obj, "FAILED", err)
                session.commit()
            logger.error("No handler for task_type=%s (id=%s)", task_type, task_id)
            return

        try:
            with self._db_factory() as session:
                result = handler(session, payload)
                if result is not None:
                    task_row = task_request_crud.get_or_none(session, task_id)
                    if task_row is not None:
                        task_row.result_json = result
                session.commit()
            with self._db_factory() as session:
                obj = task_request_crud.mark_success(session, task_id)
                self._record_status_event(session, obj, "SUCCESS")
                session.commit()
            logger.info("Task %s (%s) success", task_id, task_type)
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            logger.exception("Task %s (%s) failed: %s", task_id, task_type, err)
            try:
                with self._db_factory() as session:
                    obj = task_request_crud.mark_failed(session, task_id, error_message=err)
                    self._record_status_event(session, obj, "FAILED", err)
                    session.commit()
            except Exception:
                logger.exception("mark_failed itself failed for task %s", task_id)

    # ── recover_orphans (scheduler 启动时) ───────────────────────────
    def recover_orphans(self, threshold_seconds: int = 300) -> int:
        """启动恢复两类孤儿:

        - RUNNING 超时 → 标 FAILED (交易系统不自动重试, 人工 review)
        - PENDING 超时 → 重新 LPUSH (enqueue 写库成功但 LPUSH 丢失的场景;
          任务从未执行过, 重推不算重试; mark_running CAS 防重复消费)
        """
        count = 0
        requeue_ids: list[int] = []
        with self._db_factory() as session:
            orphan_msg = "orphaned (scheduler restart)"
            orphans = task_request_crud.find_orphan_running(session, threshold_seconds)
            for obj in orphans:
                failed = task_request_crud.mark_failed(session, obj.id, error_message=orphan_msg)
                self._record_status_event(session, failed, "FAILED", orphan_msg)
                count += 1
            pending = task_request_crud.find_orphan_pending(session, threshold_seconds)
            requeue_ids = [obj.id for obj in pending]
            session.commit()
        for task_id in requeue_ids:
            self._redis.lpush(self._queue_key, json.dumps({"task_id": task_id}))
        if count:
            logger.warning("Recovered %d orphan running task(s)", count)
        if requeue_ids:
            logger.warning("Re-queued %d orphan pending task(s): %s", len(requeue_ids), requeue_ids)
        return count


# ── API 进程单例 (controller 入队用; scheduler 进程在 start_scheduler.py 自行构造) ──
_default_dispatcher: Optional[TaskDispatcher] = None


def get_task_dispatcher() -> TaskDispatcher:
    """API 进程懒加载单例: sessionmaker + 同步 redis + 配置队列 key。"""
    global _default_dispatcher
    if _default_dispatcher is None:
        from src.configs import get_app_config
        from src.db.engines import get_session_factory
        from src.utils.redis import get_redis_client

        cfg = get_app_config()
        _default_dispatcher = TaskDispatcher(
            db_factory=get_session_factory(),
            redis_client=get_redis_client(),
            queue_key=cfg.TASK_QUEUE_KEY,
        )
    return _default_dispatcher


def reset_task_dispatcher() -> None:
    """单测使用: 重置单例。生产代码不应调用。"""
    global _default_dispatcher
    _default_dispatcher = None


# ── 默认 handler: MANUAL_CLOSE_ALL ───────────────────────────────────
@register_handler("MANUAL_CLOSE_ALL")
def _handle_manual_close_all(session, payload: dict) -> None:
    """payload: {account_id, trading_mode, reason, operator_user_id}。"""
    from src.controllers.dependencies import get_adapter
    from src.services.events.outbox import OutboxWriter
    from src.services.manual_ops import ManualOpsService

    trading_mode = payload.get("trading_mode", "testnet")
    adapter = get_adapter()
    outbox = OutboxWriter()
    svc = ManualOpsService(session=session, adapter=adapter, outbox=outbox)
    closed = svc.manual_close_all(
        account_id=int(payload["account_id"]),
        trading_mode=trading_mode,
        reason=str(payload.get("reason", "scheduler-dispatch")),
        operator_user_id=int(payload["operator_user_id"]),
    )
    return {"closed_positions": closed}


@register_handler("EMERGENCY_STOP")
def _handle_emergency_stop(session, payload: dict) -> dict:
    from src.common.enums import OrderStatus, PositionStatus
    from src.controllers.dependencies import get_adapter
    from src.models.audit_log import AuditLog
    from src.models.order import Order
    from src.models.position import Position
    from src.services.events.outbox import OutboxWriter
    from src.services.execution.order_cancel import OrderCancelService
    from src.services.manual_ops import ManualOpsService
    from src.services.risk.kill_switch import KillSwitchService

    trading_mode = payload.get("trading_mode", "testnet")
    account_id = int(payload.get("account_id", 1))
    adapter = get_adapter()
    cancel_ok: list[dict] = []
    cancel_failed: list[dict] = []
    close_ok: list[dict] = []
    close_failed: list[dict] = []

    if payload.get("cancel_open_orders") is True:
        orders = session.query(Order).filter(
            Order.account_id == account_id,
            Order.trading_mode == trading_mode,
            Order.status.in_([OrderStatus.PENDING.value, OrderStatus.PARTIALLY_FILLED.value]),
        ).all()
        cancel_svc = OrderCancelService(session, adapter)
        for order in orders:
            try:
                out = cancel_svc.cancel(
                    order_id=order.id, trading_mode=trading_mode,
                    operator_user_id=int(payload["operator_user_id"]),
                    confirmation="CANCEL ORDER", reason="emergency_stop",
                    account_id=account_id,
                )
                cancel_ok.append(out)
            except Exception as exc:
                cancel_failed.append({"order_id": order.id, "reason": str(exc)})

    positions = session.query(Position).filter(
        Position.account_id == account_id,
        Position.trading_mode == trading_mode,
        Position.status == PositionStatus.OPEN.value,
    ).all()
    ops = ManualOpsService(session, adapter, outbox=OutboxWriter())
    for pos in positions:
        try:
            trade = ops.manual_close_position(
                position_id=pos.id, reason=f"emergency_stop:{payload.get('reason', '')}",
                operator_user_id=int(payload["operator_user_id"]),
                trading_mode=trading_mode,
            )
            session.refresh(pos)
            if trade is None or pos.status != PositionStatus.CLOSED.value:
                close_failed.append({"position_id": pos.id, "reason": "close_failed_or_unfilled"})
                pos.sl_protection_status = "UNPROTECTED"
                from src.models.risk_event import RiskEvent
                from src.services.execution.protective_stop_loss import ProtectiveStopLossService
                session.add(RiskEvent(
                    account_id=account_id, trading_mode=trading_mode,
                    event_type="PROTECTIVE_SL_FAILED", symbol=pos.symbol,
                    triggered_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                    description="emergency_stop close_failed residual", resolved=False, position_id=pos.id,
                ))
                try:
                    ProtectiveStopLossService(session, adapter).ensure_stop_loss(pos, replace=True)
                except Exception:
                    pass
            else:
                close_ok.append({"position_id": pos.id, "trade_id": trade.id})
        except Exception as exc:
            close_failed.append({"position_id": pos.id, "reason": str(exc)})
            pos.sl_protection_status = "UNPROTECTED"
            from src.models.risk_event import RiskEvent
            from src.services.execution.protective_stop_loss import ProtectiveStopLossService
            session.add(RiskEvent(
                account_id=account_id, trading_mode=trading_mode,
                event_type="PROTECTIVE_SL_FAILED", symbol=pos.symbol,
                triggered_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                description=f"emergency_stop exception residual: {exc}"[:500], resolved=False, position_id=pos.id,
            ))
            try:
                ProtectiveStopLossService(session, adapter).ensure_stop_loss(pos, replace=True)
            except Exception as sl_exc:
                logger.warning("emergency_stop fallback ensure_stop_loss failed pos=%s err=%s", pos.id, sl_exc)

    status = "completed" if not close_failed and not cancel_failed else "partial"
    result = {
        "engine": "paused" if KillSwitchService(session).is_paused() else KillSwitchService(session).state(),
        "cancel_orders": {"ok": cancel_ok, "failed": cancel_failed},
        "close_positions": {"ok": close_ok, "failed": close_failed},
        "status": status,
    }
    session.add(AuditLog(
        account_id=account_id, user_id=int(payload["operator_user_id"]),
        action="emergency_stop", resource_type="kill_switch", resource_id="emergency_stop",
        before_json={"engine": "active"},
        after_json=result,
    ))
    session.flush()
    return result
