"""首次启动向导 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from src.common.api_response import api_response
from src.common.response.response_schema import Response
from src.configs.app_configs import get_settings
from src.controllers.dependencies import get_adapter
from src.db.session import get_db
from src.schemas.safety import (
    OnboardingCompleteRequest,
    OnboardingSelfCheckRequest,
    OnboardingStatusOut,
    OnboardingSummaryOut,
)
from src.services.system.onboarding import OnboardingService
from src.services.system.permissions import require_permission

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])


def _mode() -> str:
    settings = get_settings()
    mode = settings.TRADING_MODE
    return mode.value if hasattr(mode, "value") else str(mode)


@router.get("/summary", response_model=Response[OnboardingSummaryOut])
@api_response()
def onboarding_summary(
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("trade.view")),
    adapter=Depends(get_adapter),
):
    return OnboardingService(db, adapter).summary(account_id=1, trading_mode=_mode())


@router.get("/status", response_model=Response[OnboardingStatusOut])
@api_response()
def onboarding_status(
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("system.exchange_config")),
    adapter=Depends(get_adapter),
):
    return OnboardingService(db, adapter).status_out(account_id=1, trading_mode=_mode())


@router.post("/self-check", response_model=Response[OnboardingStatusOut])
@api_response()
def onboarding_self_check(
    body: OnboardingSelfCheckRequest | None = None,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("system.exchange_config")),
    adapter=Depends(get_adapter),
):
    out = OnboardingService(db, adapter).self_check(account_id=1, trading_mode=_mode())
    db.commit()
    return out


@router.post("/complete", response_model=Response[OnboardingStatusOut])
@api_response()
def onboarding_complete(
    body: OnboardingCompleteRequest,
    db: Session = Depends(get_db),
    current_admin=Depends(require_permission("system.exchange_config")),
    adapter=Depends(get_adapter),
):
    symbols = [s.model_dump() for s in body.enabled_symbols] if body.enabled_symbols else None
    out = OnboardingService(db, adapter).complete(
        account_id=1, trading_mode=_mode(), confirmation=body.confirmation,
        checklist_ack=body.checklist_ack.model_dump(),
        ack_mainnet_real_funds=body.ack_mainnet_real_funds,
        enabled_symbols=symbols, operator_user_id=current_admin.id, reason=body.reason,
    )
    db.commit()
    return out
