"""订单对账 scanner。"""
from __future__ import annotations

import logging

logger = logging.getLogger("scheduler.order_reconcile")


def order_reconcile_job() -> None:
    from src.configs.app_configs import get_settings
    from src.controllers.dependencies import get_adapter
    from src.db.session import get_db_session
    from src.services.execution.order_executor import OrderExecutor

    settings = get_settings()
    mode = settings.TRADING_MODE.value if hasattr(settings.TRADING_MODE, "value") else settings.TRADING_MODE
    try:
        with get_db_session() as db:
            OrderExecutor(db, get_adapter()).reconcile_open_orders(trading_mode=mode)
            db.commit()
    except Exception:
        logger.exception("order_reconcile_job failed")
