"""Tasks router — 异步任务状态查询 (project.md §8 三层持久化的 HTTP 兜底层)。

  GET /api/tasks/{task_id}

管理员可读全部任务; 具备 system.emergency_stop 的交易员只能读急停任务。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.exception.errors import DBException, ServiceException
from src.common.response.response_code import ErrorCode
from src.configs.app_configs import get_settings
from src.controllers.dependencies import get_current_user
from src.cruds.task_request_crud import task_request_crud
from src.db.session import get_db
from src.services.auth import ensure_user_is_admin
from src.services.system.permissions import has_permission

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def _trading_mode() -> str:
    settings = get_settings()
    mode = settings.TRADING_MODE
    return mode.value if hasattr(mode, "value") else str(mode)


@router.get("/{task_id}")
@api_response()
def get_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    is_admin = True
    try:
        ensure_user_is_admin(current_user.role)
    except PermissionError:
        is_admin = False
    can_read_emergency = has_permission(current_user.role, "system.emergency_stop")
    if not is_admin and not can_read_emergency:
        raise ServiceException("Forbidden: requires admin or system.emergency_stop", error_code=ErrorCode.FORBIDDEN)

    task = task_request_crud.get_or_none(db, task_id)
    # 跨模式与不存在使用同一错误, 避免先按任务类型返回 403 暴露另一模式任务
    if task is None or task.trading_mode != _trading_mode():
        raise DBException(error_code=ErrorCode.NOT_FOUND, message="task not found")
    if not is_admin and task.task_type != "EMERGENCY_STOP":
        raise ServiceException("Forbidden: traders can only read emergency-stop tasks", error_code=ErrorCode.FORBIDDEN)
    return {
        "id": task.id,
        "task_type": task.task_type,
        "status": task.status,
        "attempts": task.attempts,
        "enqueued_at": task.enqueued_at.isoformat() if task.enqueued_at else None,
        "started_at": task.started_at.isoformat() if task.started_at else None,
        "finished_at": task.finished_at.isoformat() if task.finished_at else None,
        "error_message": task.error_message,
        "trading_mode": task.trading_mode,
        "result": task.result_json,
    }
