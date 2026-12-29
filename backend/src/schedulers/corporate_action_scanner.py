"""停牌/拆股/下架自动平仓 scanner。"""
from __future__ import annotations

import logging

logger = logging.getLogger("scheduler.corporate_action")


def corporate_action_job() -> None:
    from src.configs.app_configs import get_settings
    from src.controllers.dependencies import get_adapter
    from src.db.session import get_db_session
    from src.services.events.outbox import OutboxWriter
    from src.services.execution.corporate_action import CorporateActionService

    settings = get_settings()
    mode = settings.TRADING_MODE.value if hasattr(settings.TRADING_MODE, "value") else settings.TRADING_MODE
    try:
        with get_db_session() as db:
            CorporateActionService(db, get_adapter(), outbox=OutboxWriter()).run_once(trading_mode=mode)
            db.commit()
    except Exception:
        logger.exception("corporate_action_job failed")
