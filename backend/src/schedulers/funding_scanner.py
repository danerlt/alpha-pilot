"""资金费记账 scanner。"""
from __future__ import annotations

import logging

logger = logging.getLogger("scheduler.funding")


def funding_job() -> None:
    from src.configs.app_configs import get_settings
    from src.controllers.dependencies import get_adapter
    from src.db.session import get_db_session
    from src.services.execution.funding_service import FundingService

    settings = get_settings()
    mode = settings.TRADING_MODE.value if hasattr(settings.TRADING_MODE, "value") else settings.TRADING_MODE
    try:
        with get_db_session() as db:
            FundingService(db, get_adapter()).sync(trading_mode=mode)
            db.commit()
    except Exception:
        logger.exception("funding_job failed")
