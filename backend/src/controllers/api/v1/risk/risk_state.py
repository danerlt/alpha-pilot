"""Risk state — GET /api/risk/state (webapp 架构 B2)。

前端顶栏风控胶囊/HALTED 联动的主动拉取口; 状态迁移的实时推送走
`risk.state` 事件 (pause/resume/熔断触发与解除时发布)。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.response.response_schema import Response
from src.configs.app_configs import get_settings
from src.controllers.dependencies import get_adapter, get_current_user
from src.db.session import get_db
from src.schemas.risk_read import RiskLimitsOut, RiskStateOut
from src.schemas.safety import UnrealizedPnlRiskOut
from src.services.risk.risk_state import RiskStateService
from src.services.system.permissions import require_permission

router = APIRouter(prefix="/api/risk", tags=["risk"])


@router.get("/state", response_model=Response[RiskStateOut])
@api_response()
def get_risk_state(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """风控状态快照: OK|WARN|HALTED + 日亏/仓位占比/regime (要求登录)。"""
    settings = get_settings()
    mode = settings.TRADING_MODE
    return RiskStateService(db).compute(
        trading_mode=mode.value if hasattr(mode, "value") else mode,
    )


@router.get("/limits", response_model=Response[RiskLimitsOut])
@api_response()
def get_risk_limits(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """硬风控阈值只读视图 (联调缺口#7): active RiskProfile + runtime 覆盖生效值。"""
    from src.services.risk.hard_limits import read_limits

    return read_limits(db)


@router.post("/limits", response_model=Response[RiskLimitsOut])
@api_response()
def update_risk_limits(
    body: dict,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("risk.edit_hard_limits")),
):
    """运行期修改硬风控阈值: 必须 confirmation, 写前后值审计。AI 不可调用。"""
    from src.schemas.risk_read import RiskLimitsUpdate
    from src.services.risk.hard_limits import update_limits

    parsed = RiskLimitsUpdate.model_validate(body)
    result = update_limits(
        db,
        confirmation=parsed.confirmation,
        changes=parsed.changes,
        reason=parsed.reason,
        operator_user_id=current_admin.id,
        source="human",
    )
    db.commit()
    return result


@router.get("/unrealized-pnl", response_model=Response[UnrealizedPnlRiskOut])
@api_response()
def get_unrealized_pnl(
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("trade.view")),
    adapter=Depends(get_adapter),
):
    from src.services.risk.unrealized_pnl import UnrealizedPnlRiskService

    settings = get_settings()
    mode = settings.TRADING_MODE.value if hasattr(settings.TRADING_MODE, "value") else settings.TRADING_MODE
    snap = UnrealizedPnlRiskService(db, adapter).evaluate(account_id=1, trading_mode=mode, refresh_prices=True)
    db.commit()
    return {
        "trading_mode": mode,
        "max_single_futures_loss_pct": snap["metrics"]["max_single_futures_loss_pct"],
        "max_single_spot_loss_pct": snap["metrics"]["max_single_spot_loss_pct"],
        "total_unrealized_loss_pct": snap["metrics"]["total_unrealized_loss_pct"],
        "total_equity_drawdown_pct": snap["metrics"]["total_equity_drawdown_pct"],
        "max_futures_isolated_unrealized_loss_pct": snap["limits"]["max_futures_isolated_unrealized_loss_pct"],
        "max_spot_unrealized_loss_pct": snap["limits"]["max_spot_unrealized_loss_pct"],
        "max_total_unrealized_loss_pct": snap["limits"]["max_total_unrealized_loss_pct"],
        "max_total_equity_drawdown_pct": snap["limits"]["max_total_equity_drawdown_pct"],
        "state": snap["state"],
        "market_data_stale": snap["market_data_stale"],
        "breaker_active": snap["breaker_active"],
        "active_breaker_event_id": snap["active_breaker_event_id"],
    }
