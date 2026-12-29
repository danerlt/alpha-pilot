"""G-12 调度器心跳 — GET /api/engine/heartbeat。"""
from __future__ import annotations

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.exception.errors import ServiceException
from src.common.response.response_code import ErrorCode
from src.common.response.response_schema import Response
from src.controllers.dependencies import get_current_user
from src.db.session import get_db
from src.schemas.engine_heartbeat import EngineHeartbeatRead
from src.services.system.engine_heartbeat import evaluate_heartbeat
from src.services.system.permissions import has_permission

router = APIRouter(prefix="/api/engine", tags=["engine"])


def require_heartbeat_reader(
    authorization: str | None = Header(default=None),
    ap_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
):
    """契约: 未登录 HTTP 401; 登录后校验 trade.view。"""
    try:
        user = get_current_user(authorization=authorization, ap_token=ap_token, db=db)
    except ServiceException as exc:
        if exc.error_code == ErrorCode.AUTH_ERROR:
            raise HTTPException(status_code=401, detail="Unauthorized") from exc
        raise
    if not has_permission(user.role, "trade.view"):
        raise ServiceException("Forbidden: requires trade.view", error_code=ErrorCode.FORBIDDEN)
    return user


@router.get("/heartbeat", response_model=Response[EngineHeartbeatRead])
@api_response()
def get_engine_heartbeat(
    db: Session = Depends(get_db),
    current_user=Depends(require_heartbeat_reader),
):
    """只读心跳。需要登录且具备 trade.view; 只返回当前 trading_mode。"""
    _ = current_user
    payload = evaluate_heartbeat(db)
    db.commit()
    return payload
