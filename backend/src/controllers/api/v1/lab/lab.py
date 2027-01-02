"""Lab — /api/lab 策略实验室域 (handoff 3.5 + issue #10 contract v1)。

权限 (P4 RBAC 矩阵): 查看=lab.view (全角色); 提交/启动/终止=lab.submit_candidate
(trader+); 批准灰度/上线=lab.approve_promote (admin+)。门槛校验在服务端。
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.response.response_schema import Response
from src.configs.app_configs import get_settings
from src.db.session import get_db
from src.schemas.lab_read import (
    LabActiveVersionsRead,
    LabBacktestRunRead,
    LabCandidateRead,
    LabEvolutionStatusRead,
    LabHistoryItemRead,
    LabLearningRecordRead,
    LabVersionRead,
)
from src.services.events.outbox import OutboxWriter
from src.services.lab.evolution_controller import EvolutionController
from src.services.lab.lab_backtest_service import LabBacktestService
from src.services.lab.lab_service import LabService
from src.services.lab.learning_recorder import LearningRecorder
from src.services.lab.parameter_version_service import ParameterVersionService
from src.services.system.permissions import require_permission

router = APIRouter(prefix="/api/lab", tags=["lab"])


class LabCandidateCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    params: dict = Field(default_factory=dict)
    shadow_days_target: int = Field(default=14, ge=1, le=90)


class LabTerminateCreate(BaseModel):
    reason: str = Field(default="", max_length=500)


class LabPromoteCreate(BaseModel):
    canary_scope: dict | None = None


class LabRollbackCreate(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    slot: str | None = None
    target_version_id: int | None = None


class LabEvolutionControlCreate(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class LabBacktestRunCreate(BaseModel):
    symbols: list[str] | None = None
    market_types: list[str] | None = None
    timeframe: str | None = None
    params: dict | None = None
    candidate_id: int | None = None
    agent_version_id: int | None = None


def _mode() -> str:
    mode = get_settings().TRADING_MODE
    return mode.value if hasattr(mode, "value") else mode


def _svc(db: Session) -> LabService:
    return LabService(db, outbox=OutboxWriter())


@router.get("/candidates", response_model=Response[list[LabCandidateRead]])
@api_response()
def list_candidates(
    stage: str | None = Query(default=None),
    source: str | None = Query(default=None),
    history_status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.view")),
):
    """候选列表: stage/影子进度/影子 vs 线上对比/promote 门槛状态。"""
    return _svc(db).list_candidates(
        trading_mode=_mode(), stage=stage, source=source, history_status=history_status,
    )


@router.post("/candidates", response_model=Response[LabCandidateRead])
@api_response()
def submit_candidate(
    body: LabCandidateCreate,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.submit_candidate")),
):
    """提交候选 (人工提案) → QUEUED，并触发历史验证。"""
    svc = _svc(db)
    row = svc.submit(
        name=body.name, description=body.description, params=body.params,
        trading_mode=_mode(), user_id=current_user.id,
        shadow_days_target=body.shadow_days_target,
    )
    return svc.candidate_detail(row)


@router.post("/candidates/{candidate_id}/history-validate", response_model=Response[LabCandidateRead])
@api_response()
def history_validate_candidate(
    candidate_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.submit_candidate")),
):
    """对 QUEUED 候选跑/重跑历史验证。"""
    svc = _svc(db)
    row = svc.history_validate(
        candidate_id=candidate_id, user_id=current_user.id, trading_mode=_mode(),
    )
    return svc.candidate_detail(row)


@router.post("/candidates/{candidate_id}/start", response_model=Response[LabCandidateRead])
@api_response()
def start_candidate(
    candidate_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.submit_candidate")),
):
    """开始影子运行: QUEUED → SHADOW。须 history_status=passed。"""
    svc = _svc(db)
    row = svc.start_shadow(
        candidate_id=candidate_id, user_id=current_user.id, trading_mode=_mode(),
    )
    return svc.candidate_detail(row)


@router.post("/candidates/{candidate_id}/promote", response_model=Response[LabCandidateRead])
@api_response()
def promote_candidate(
    candidate_id: int,
    body: LabPromoteCreate | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.approve_promote")),
):
    """申请灰度/上线 (admin+): SHADOW→CANARY 须 canary_scope; CANARY→LIVE 校验灰度证据。"""
    svc = _svc(db)
    row = svc.promote(
        candidate_id=candidate_id, user_id=current_user.id, trading_mode=_mode(),
        canary_scope=(body.canary_scope if body is not None else None),
    )
    return svc.candidate_detail(row)


@router.post("/candidates/{candidate_id}/terminate", response_model=Response[LabCandidateRead])
@api_response()
def terminate_candidate(
    candidate_id: int,
    body: LabTerminateCreate,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.submit_candidate")),
):
    """终止归档 → RETIRED。当前 applied 候选须先回滚。"""
    svc = _svc(db)
    row = svc.terminate(
        candidate_id=candidate_id, user_id=current_user.id,
        trading_mode=_mode(), reason=body.reason,
    )
    return svc.candidate_detail(row)


@router.post("/backtests/run", response_model=Response[LabBacktestRunRead])
@api_response()
def run_lab_backtest(
    body: LabBacktestRunCreate,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.submit_candidate")),
):
    """只读试跑 BTC/ETH 回放并落库，不改写任何候选 history_status。"""
    return LabBacktestService(db).run_readonly(
        trading_mode=_mode(), user_id=current_user.id, symbols=body.symbols,
        market_types=body.market_types, timeframe=body.timeframe, params=body.params,
        candidate_id=body.candidate_id, agent_version_id=body.agent_version_id,
    )


@router.get("/backtests", response_model=Response[list[LabBacktestRunRead]])
@api_response()
def list_lab_backtests(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.view")),
):
    """回放历史列表。智能体试跑记录按 owner_user_id 过滤。"""
    return LabBacktestService(db).list_runs(trading_mode=_mode(), user_id=current_user.id, limit=limit)


@router.get("/backtests/{run_id}", response_model=Response[LabBacktestRunRead])
@api_response()
def get_lab_backtest(
    run_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.view")),
):
    """单次回放完整报告。跨模式或越权统一 404。"""
    return LabBacktestService(db).get_run(run_id=run_id, trading_mode=_mode(), user_id=current_user.id)


@router.get("/history", response_model=Response[list[LabHistoryItemRead]])
@api_response()
def lab_history(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.view")),
):
    """promote/rollback/retire 时间线 (rollback 带触发原因)。"""
    return _svc(db).history(trading_mode=_mode(), limit=limit)


@router.get("/learning-records", response_model=Response[list[LabLearningRecordRead]])
@api_response()
def list_learning_records(
    symbol: str | None = Query(default=None),
    market_type: str | None = Query(default=None),
    asset_class: str | None = Query(default=None),
    position_side: str | None = Query(default=None),
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.view")),
):
    """平仓学习记录只读列表。"""
    from_ts = datetime.fromisoformat(from_) if from_ else None
    to_ts = datetime.fromisoformat(to) if to else None
    return LearningRecorder(db).list_records(
        trading_mode=_mode(), symbol=symbol, market_type=market_type,
        asset_class=asset_class, position_side=position_side,
        from_ts=from_ts, to_ts=to_ts, limit=limit,
    )


@router.get("/versions", response_model=Response[list[LabVersionRead]])
@api_response()
def list_versions(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.view")),
):
    """当前 trading_mode 的参数版本列表。"""
    return ParameterVersionService(db).list_versions(trading_mode=_mode(), limit=limit)


@router.get("/versions/active", response_model=Response[LabActiveVersionsRead])
@api_response()
def active_versions(
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.view")),
):
    """当前上线版本与当前灰度版本。"""
    return ParameterVersionService(db).active_payload(trading_mode=_mode())


@router.post("/versions/rollback", response_model=Response[LabActiveVersionsRead])
@api_response()
def rollback_version(
    body: LabRollbackCreate,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.approve_promote")),
):
    """按 slot 回滚参数版本。省略 slot 拒绝。"""
    return _svc(db).rollback_version(
        trading_mode=_mode(), slot=body.slot, target_version_id=body.target_version_id,
        reason=body.reason, user_id=current_user.id, trigger_source="manual_rollback",
    )


@router.get("/evolution/status", response_model=Response[LabEvolutionStatusRead])
@api_response()
def evolution_status(
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.view")),
):
    return EvolutionController(db).status(trading_mode=_mode())


@router.post("/evolution/pause", response_model=Response[LabEvolutionStatusRead])
@api_response()
def evolution_pause(
    body: LabEvolutionControlCreate,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.approve_promote")),
):
    return EvolutionController(db, outbox=OutboxWriter()).pause(
        trading_mode=_mode(), user_id=current_user.id, reason=body.reason,
    )


@router.post("/evolution/resume", response_model=Response[LabEvolutionStatusRead])
@api_response()
def evolution_resume(
    body: LabEvolutionControlCreate,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("lab.approve_promote")),
):
    return EvolutionController(db, outbox=OutboxWriter()).resume(
        trading_mode=_mode(), user_id=current_user.id, reason=body.reason,
    )
