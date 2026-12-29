"""交易所过滤器同步 scanner。"""
from __future__ import annotations

import logging

logger = logging.getLogger("scheduler.filter_sync")


def filter_sync_job() -> None:
    from src.controllers.dependencies import get_adapter
    from src.cruds.symbol_config_crud import symbol_config_crud
    from src.db.session import get_db_session
    from src.services.execution.symbol_filter import SymbolFilterService

    try:
        with get_db_session() as db:
            adapter = get_adapter()
            svc = SymbolFilterService(db, adapter)
            for cfg in symbol_config_crud.find_enabled(db):
                svc.sync_filters(cfg.exchange_symbol or cfg.symbol, cfg.market_type or "SPOT")
            db.commit()
    except Exception:
        logger.exception("filter_sync_job failed")
