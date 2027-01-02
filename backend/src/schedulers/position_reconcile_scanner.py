"""持仓对账周期任务。"""
from __future__ import annotations

from src.utils.log import get_logger

logger = get_logger(__name__)


def reconcile_positions_job(*, trigger_source: str = "scheduler") -> None:
    from src.configs.app_configs import get_settings
    from src.controllers.dependencies import get_adapter
    from src.db.session import get_db_session
    from src.services.execution.reconciliation import ReconciliationService

    settings = get_settings()
    mode = settings.TRADING_MODE.value if hasattr(settings.TRADING_MODE, "value") else settings.TRADING_MODE
    try:
        with get_db_session() as db:
            ReconciliationService(db, get_adapter()).run_once(
                account_id=1, trading_mode=mode, trigger_source=trigger_source,
                dry_run=False, acquire_lock=True, raise_on_lock_conflict=False,
            )
            if trigger_source == "scheduler":
                ReconciliationService(db, get_adapter()).cleanup_history()
            db.commit()
        from src.services.system.engine_heartbeat import persist_job_heartbeat

        persist_job_heartbeat(loop="position_reconcile", trading_mode=mode, last_result="ok")
    except Exception:
        logger.exception("position reconcile job failed")
