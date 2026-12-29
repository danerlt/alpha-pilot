"""Decisions — /api/decisions."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.response.response_schema import Response
from src.configs.app_configs import get_settings
from src.controllers.dependencies import get_current_user
from src.cruds.risk_event_crud import risk_event_crud
from src.db.session import get_db
from src.models.decision import AIDecision
from src.schemas.strategy_read import DecisionDetailOut, DecisionRead
from src.services.strategy.decision_detail import DecisionDetailService

router = APIRouter(prefix="/api/decisions", tags=["decisions"])


@router.get("", response_model=Response[list[DecisionRead]])
@api_response()
def list_decisions(
    # post-Plan5 安全审计 M3: limit 加上限防 DoS / OOM
    limit: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """返回最近 N 条 AI 决策记录 (要求登录)。"""
    settings = get_settings()
    rows = (
        db.query(AIDecision)
        .filter(
            AIDecision.trading_mode == settings.TRADING_MODE.value,
            AIDecision.source != "shadow",  # 影子链决策只进实验室对比, 不混决策流
        )
        .order_by(AIDecision.decided_at.desc())
        .limit(limit)
        .all()
    )
    verdicts = risk_event_crud.find_guard_verdicts(db, [d.id for d in rows])
    return [
        {
            "id": d.id, "symbol": d.symbol, "timeframe": d.timeframe,
            "action": d.action,
            "guard_verdict": verdicts.get(d.id),
            "confidence": float(d.confidence) if d.confidence else None,
            "entry_price": float(d.entry_price) if d.entry_price else None,
            "stop_loss": float(d.stop_loss) if d.stop_loss else None,
            "take_profit": float(d.take_profit) if d.take_profit else None,
            "position_size_pct": float(d.position_size_pct) if d.position_size_pct else None,
            "strategy_mode": d.strategy_mode,
            "reasoning": d.reasoning,
            "risk_note": d.risk_note,
            "is_fallback": d.is_fallback,
            "decided_at": d.decided_at.isoformat(),
            "market_type": d.market_type,
            "asset_class": d.asset_class,
            "leverage": float(d.leverage) if d.leverage is not None else None,
        }
        for d in rows
    ]


@router.get("/{decision_id}", response_model=Response[DecisionDetailOut])
@api_response()
def get_decision_detail(
    decision_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """决策详情: features 快照 + review + 守卫记录 + 关联订单 (要求登录)。"""
    settings = get_settings()
    return DecisionDetailService(db).get_detail(
        decision_id, trading_mode=settings.TRADING_MODE.value,
    )
