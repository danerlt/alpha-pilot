"""持仓对账 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.exception.errors import DBException
from src.common.numeric import validate_finite_number
from src.common.response.response_code import ErrorCode
from src.common.response.response_schema import Response
from src.configs.app_configs import get_settings
from src.controllers.dependencies import get_adapter
from src.db.session import get_db
from src.models.reconciliation import ReconciliationItem, ReconciliationRun
from src.schemas.safety import (
    ReconciliationAckOut,
    ReconciliationAckRequest,
    ReconciliationRunDetailOut,
    ReconciliationRunRead,
    ReconciliationTriggerRequest,
)
from src.services.execution.reconciliation import ReconciliationService
from src.services.system.permissions import require_permission

router = APIRouter(prefix="/api/reconciliation", tags=["reconciliation"])


def _mode() -> str:
    settings = get_settings()
    mode = settings.TRADING_MODE
    return mode.value if hasattr(mode, "value") else str(mode)


def _run_read(run: ReconciliationRun) -> dict:
    return {
        "id": run.id, "account_id": run.account_id, "trading_mode": run.trading_mode,
        "trigger_source": run.trigger_source, "triggered_by_user_id": run.triggered_by_user_id,
        "dry_run": run.dry_run, "status": run.status, "severity": run.severity,
        "discrepancy_count": run.discrepancy_count, "critical_count": run.critical_count,
        "summary_json": run.summary_json, "resolved": run.resolved,
        "resolved_by_user_id": run.resolved_by_user_id,
        "resolved_at": run.resolved_at.isoformat() if run.resolved_at else None,
        "resolve_reason": run.resolve_reason,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "error_message": run.error_message,
    }


def _item_read(item: ReconciliationItem) -> dict:
    return {
        "id": item.id, "run_id": item.run_id, "account_id": item.account_id,
        "trading_mode": item.trading_mode, "category": item.category, "symbol": item.symbol,
        "market_type": item.market_type, "discrepancy_type": item.discrepancy_type,
        "severity": item.severity, "local_snapshot_json": item.local_snapshot_json,
        "exchange_snapshot_json": item.exchange_snapshot_json,
        "delta_qty": float(item.delta_qty) if item.delta_qty is not None else None,
        "delta_notional_usdt": float(item.delta_notional_usdt) if item.delta_notional_usdt is not None else None,
        "auto_action": item.auto_action, "detail": item.detail,
    }


@router.get("/runs", response_model=Response[list[ReconciliationRunRead]])
@api_response()
def list_runs(
    limit: int = Query(default=20),
    severity: str | None = Query(default=None),
    unresolved_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("trade.view")),
):
    limit_n = int(validate_finite_number(limit, field="limit", min_val=1, max_val=100, integer_only=True))
    mode = _mode()
    q = (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.account_id == 1)
        .filter(ReconciliationRun.trading_mode == mode)
    )
    if severity:
        q = q.filter(ReconciliationRun.severity == severity)
    if unresolved_only:
        q = q.filter(ReconciliationRun.resolved.is_(False))
    rows = q.order_by(ReconciliationRun.started_at.desc()).limit(limit_n).all()
    return [_run_read(r) for r in rows]


@router.get("/runs/{run_id}", response_model=Response[ReconciliationRunDetailOut])
@api_response()
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("trade.view")),
):
    mode = _mode()
    run = db.get(ReconciliationRun, run_id)
    if run is None or run.trading_mode != mode or run.account_id != 1:
        raise DBException(error_code=ErrorCode.NOT_FOUND, message="对账批次不存在")
    items = (
        db.query(ReconciliationItem)
        .filter(ReconciliationItem.run_id == run.id)
        .filter(ReconciliationItem.account_id == 1)
        .filter(ReconciliationItem.trading_mode == mode)
        .order_by(ReconciliationItem.id.asc())
        .all()
    )
    return {"run": _run_read(run), "items": [_item_read(i) for i in items]}


@router.post("/run", response_model=Response[ReconciliationRunDetailOut])
@api_response()
def trigger_run(
    body: ReconciliationTriggerRequest,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("system.exchange_config")),
    adapter=Depends(get_adapter),
):
    mode = _mode()
    run = ReconciliationService(db, adapter).run_once(
        account_id=1, trading_mode=mode, trigger_source="manual",
        dry_run=body.dry_run, triggered_by_user_id=current_admin.id,
        raise_on_lock_conflict=True,
    )
    db.commit()
    items = (
        db.query(ReconciliationItem)
        .filter(ReconciliationItem.run_id == run.id)
        .filter(ReconciliationItem.trading_mode == mode)
        .all()
    )
    return {"run": _run_read(run), "items": [_item_read(i) for i in items]}


@router.post("/runs/{run_id}/acknowledge", response_model=Response[ReconciliationAckOut])
@api_response()
def acknowledge_run(
    run_id: int,
    body: ReconciliationAckRequest,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("system.exchange_config")),
    adapter=Depends(get_adapter),
):
    mode = _mode()
    out = ReconciliationService(db, adapter).acknowledge(
        run_id=run_id, account_id=1, trading_mode=mode,
        confirmation=body.confirmation, reason=body.reason,
        operator_user_id=current_admin.id,
    )
    db.commit()
    return out
