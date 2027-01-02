"""Commands router — 手动操作 / KillSwitch 端点 (Plan 3 Part B)。

  POST /api/commands/close-position/{position_id}
  POST /api/commands/close-all              (body: {confirmation: "CLOSE ALL", reason})
                                            → 异步入队, 返回 {task_id, status: "queued"},
                                              结果查 GET /api/tasks/{task_id} (spec §4.9.1)
  POST /api/commands/resolve-breaker/{event_id}
  POST /api/commands/pause                  (body: {reason})
  POST /api/commands/resume                 (body: {reason})
  GET  /api/commands/kill-switch            → 当前 active/paused

危险操作要求 body.confirmation 字段防误触; 全部走 ManualOpsService /
KillSwitchService, 自动写 audit_logs + manual.override 事件。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.exception.errors import DBException, ParamsException
from src.common.response.response_code import ErrorCode
from src.configs.app_configs import get_settings
from src.controllers.dependencies import get_adapter
from src.db.session import get_db
from src.schemas.command import (
    CloseAllCreate,
    ClosePositionCreate,
    EmergencyStopCreate,
    PauseCreate,
    ResolveBreakerCreate,
    ResumeCreate,
)
from src.services.events.outbox import OutboxWriter
from src.services.manual_ops import ManualOpsService
from src.services.risk.kill_switch import KillSwitchService
from src.services.risk.risk_state import RiskStateService
from src.services.system.permissions import require_permission
from src.services.task_dispatcher import get_task_dispatcher

router = APIRouter(prefix="/api/commands", tags=["commands"])


def _publish_risk_state(db: Session, *, trace: str) -> None:
    """状态迁移点发布 risk.state 事件 (webapp 架构 B2); 与业务写同事务。"""
    settings = get_settings()
    mode = settings.TRADING_MODE
    RiskStateService(db, outbox=OutboxWriter()).publish(
        trading_mode=mode.value if hasattr(mode, "value") else mode,
        trace_id=trace,
    )


# 旧名 _adapter 保留为别名 — 测试通过 monkeypatch src.controllers.api.v1.risk.commands._adapter
# 的方式注入 mock; 见 backend/tests/api/test_commands.py
_adapter = get_adapter


# ----- Endpoints ------------------------------------------------------------
# 所有写操作要求 admin (require_admin), 防止未授权调用. (Critical fix C1)


@router.post("/close-position/{position_id}")
@api_response()
def close_position(
    position_id: int,
    body: ClosePositionCreate,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("trade.manual_order")),
):
    svc = ManualOpsService(db, _adapter(), outbox=OutboxWriter())
    settings = get_settings()
    mode = settings.TRADING_MODE.value if hasattr(settings.TRADING_MODE, "value") else settings.TRADING_MODE
    trade = svc.manual_close_position(
        position_id=position_id, reason=body.reason,
        operator_user_id=current_admin.id,
        trading_mode=mode, quantity=body.quantity,
    )
    db.commit()
    if trade is None:
        raise DBException(error_code=ErrorCode.NOT_FOUND, message="position not open or not found")
    return {"position_id": position_id, "trade_id": trade.id, "status": "closed"}


@router.post("/close-all")
@api_response()
def close_all(
    body: CloseAllCreate,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("trade.manual_order")),
):
    """一键全平 — HTTP 触发的耗时业务, 走 task_requests 异步入队 (project.md §8)。

    立即返回 task_id; 执行结果通过 GET /api/tasks/{task_id} 查询,
    或订阅 WS 的 task.status_changed 事件。
    """
    if body.confirmation != "CLOSE ALL":
        raise ParamsException("must confirm with 'CLOSE ALL'")
    settings = get_settings()
    mode = settings.TRADING_MODE.value if hasattr(settings.TRADING_MODE, "value") else settings.TRADING_MODE
    if body.trading_mode and body.trading_mode != mode:
        raise ParamsException("请求不能指定另一个 trading_mode")
    task_id = get_task_dispatcher().enqueue(
        "MANUAL_CLOSE_ALL",
        {
            "account_id": body.account_id,
            "trading_mode": mode,
            "reason": body.reason,
            "operator_user_id": current_admin.id,
        },
        trading_mode=mode,
    )
    return {"task_id": task_id, "status": "queued"}


@router.post("/emergency-stop")
@api_response()
def emergency_stop(
    body: EmergencyStopCreate,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("system.emergency_stop")),
):
    """原子急停: 先同步暂停引擎, 再入队撤单/平仓。cancel_open_orders 必填。"""
    if body.confirmation != "EMERGENCY STOP":
        raise ParamsException("must confirm with 'EMERGENCY STOP'")
    settings = get_settings()
    mode = settings.TRADING_MODE.value if hasattr(settings.TRADING_MODE, "value") else settings.TRADING_MODE
    KillSwitchService(db).pause(operator_user_id=current_admin.id, reason=f"emergency_stop:{body.reason}")
    _publish_risk_state(db, trace=f"emergency_stop:{current_admin.id}")
    db.commit()
    task_id = get_task_dispatcher().enqueue(
        "EMERGENCY_STOP",
        {
            "account_id": 1,
            "trading_mode": mode,
            "reason": body.reason,
            "cancel_open_orders": body.cancel_open_orders,
            "operator_user_id": current_admin.id,
        },
        trading_mode=mode,
    )
    return {"task_id": str(task_id), "engine": "paused"}


@router.post("/resolve-breaker/{event_id}")
@api_response()
def resolve_breaker(
    event_id: int,
    body: ResolveBreakerCreate,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("trade.engine_toggle")),
):
    from src.models.risk_event import RiskEvent
    from src.services.system.permissions import has_permission

    settings = get_settings()
    mode = settings.TRADING_MODE.value if hasattr(settings.TRADING_MODE, "value") else settings.TRADING_MODE
    event = db.get(RiskEvent, event_id)
    if event is None or event.trading_mode != mode or event.account_id != 1:
        raise DBException(error_code=ErrorCode.NOT_FOUND, message="risk_event not found")
    if event.event_type == "UNREALIZED_PNL_CIRCUIT_BREAKER" and not has_permission(current_admin.role, "risk.edit_hard_limits"):
        from src.common.exception.errors import ServiceException
        raise ServiceException("权限不足", ErrorCode.FORBIDDEN)
    svc = ManualOpsService(db, _adapter(), outbox=OutboxWriter())
    ok = svc.manual_resolve_circuit_breaker(
        risk_event_id=event_id, reason=body.reason,
        operator_user_id=current_admin.id,
        trading_mode=mode, account_id=1,
        confirmation=body.confirmation, operator_role=current_admin.role,
    )
    if ok:
        _publish_risk_state(db, trace=f"resolve_breaker:{event_id}")
    db.commit()
    if not ok:
        raise DBException(error_code=ErrorCode.NOT_FOUND, message="risk_event not found")
    return {"risk_event_id": event_id, "resolved": True}


@router.post("/pause")
@api_response()
def pause(
    body: PauseCreate,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("trade.engine_toggle")),
):
    svc = KillSwitchService(db)
    svc.pause(operator_user_id=current_admin.id, reason=body.reason)
    _publish_risk_state(db, trace=f"pause:{current_admin.id}")
    db.commit()
    return {"state": "paused"}


@router.post("/resume")
@api_response()
def resume(
    body: ResumeCreate,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("trade.engine_toggle")),
):
    if body.confirmation != "RESUME":
        raise ParamsException("must confirm with 'RESUME'")
    svc = KillSwitchService(db)
    svc.resume(operator_user_id=current_admin.id, reason=body.reason)
    _publish_risk_state(db, trace=f"resume:{current_admin.id}")
    db.commit()
    return {"state": "active"}


@router.get("/kill-switch")
@api_response()
def kill_switch_state(
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("trade.engine_toggle")),
):
    return {"state": KillSwitchService(db).state()}
