"""G-12 调度器心跳: 持久化、判定、周期告警。"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.configs.app_configs import get_settings
from src.models.engine_heartbeat import EngineHeartbeat
from src.models.risk_event import RiskEvent
from src.utils.datetime import ensure_aware

logger = logging.getLogger(__name__)

ALERT_UNAVAILABLE = "ENGINE_HEARTBEAT_UNAVAILABLE"
ALERT_RECOVERED = "ENGINE_HEARTBEAT_RECOVERED"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = ensure_aware(value)
    return aware.isoformat()


def _mode_value(trading_mode: str | None = None) -> str:
    if trading_mode:
        return trading_mode
    settings = get_settings()
    mode = settings.TRADING_MODE
    return mode.value if hasattr(mode, "value") else str(mode)


def position_monitor_stale_after(interval_seconds: int) -> int:
    return max(3 * int(interval_seconds), 30)


def strategy_loop_stale_after(interval_minutes: int) -> int:
    return 2 * int(interval_minutes) * 60 + 120


def ensure_grace(session: Session, *, trading_mode: str, started_at: datetime | None = None) -> EngineHeartbeat:
    row = session.execute(
        select(EngineHeartbeat).where(EngineHeartbeat.trading_mode == trading_mode)
    ).scalars().first()
    if row is not None:
        return row
    row = EngineHeartbeat(
        trading_mode=trading_mode,
        grace_started_at=started_at or _now(),
        unavailable_alert_open=False,
    )
    session.add(row)
    session.flush()
    return row


def mark_position_monitor_ok(session: Session, *, trading_mode: str, at: datetime | None = None) -> None:
    row = ensure_grace(session, trading_mode=trading_mode)
    row.position_monitor_last_ok_at = at or _now()
    session.flush()


def mark_strategy_loop_ok(session: Session, *, trading_mode: str, last_result: str, at: datetime | None = None) -> None:
    row = ensure_grace(session, trading_mode=trading_mode)
    row.strategy_loop_last_ok_at = at or _now()
    row.strategy_loop_last_result = last_result
    session.flush()


def _loop_eval(*, last_ok_at: datetime | None, grace_started_at: datetime, checked_at: datetime, stale_after: int) -> tuple[bool, int | None, str | None]:
    if last_ok_at is None:
        grace_age = (checked_at - ensure_aware(grace_started_at)).total_seconds()
        if grace_age > stale_after:
            return True, None, "no_heartbeat"
        return False, None, None
    age = int((checked_at - ensure_aware(last_ok_at)).total_seconds())
    if age > stale_after:
        return True, age, "stale"
    return False, age, None


def evaluate_heartbeat(session: Session, *, trading_mode: str | None = None, checked_at: datetime | None = None) -> dict:
    mode = _mode_value(trading_mode)
    now = checked_at or _now()
    row = ensure_grace(session, trading_mode=mode)
    settings = get_settings()
    pm_interval = int(settings.POSITION_MONITOR_INTERVAL_SECONDS)
    sl_interval = int(settings.STRATEGY_LOOP_INTERVAL_MINUTES) * 60
    pm_stale_after = position_monitor_stale_after(pm_interval)
    sl_stale_after = strategy_loop_stale_after(int(settings.STRATEGY_LOOP_INTERVAL_MINUTES))

    pm_stale, pm_age, pm_reason = _loop_eval(
        last_ok_at=row.position_monitor_last_ok_at, grace_started_at=row.grace_started_at,
        checked_at=now, stale_after=pm_stale_after,
    )
    sl_stale, sl_age, sl_reason = _loop_eval(
        last_ok_at=row.strategy_loop_last_ok_at, grace_started_at=row.grace_started_at,
        checked_at=now, stale_after=sl_stale_after,
    )

    reasons: list[str] = []
    if pm_stale:
        reasons.append("no_heartbeat" if pm_reason == "no_heartbeat" else "position_monitor_stale")
    if sl_stale:
        reasons.append("no_heartbeat" if sl_reason == "no_heartbeat" else "strategy_loop_stale")
    # 去重但保持稳定顺序
    deduped: list[str] = []
    for item in reasons:
        if item not in deduped:
            deduped.append(item)

    both_missing = row.position_monitor_last_ok_at is None and row.strategy_loop_last_ok_at is None
    if pm_stale or sl_stale:
        status = "unavailable"
    elif both_missing:
        status = "starting"
    else:
        status = "available"

    return {
        "trading_mode": mode,
        "engine_status": status,
        "checked_at": _iso(now),
        "position_monitor": {
            "last_ok_at": _iso(row.position_monitor_last_ok_at),
            "interval_seconds": pm_interval,
            "stale_after_seconds": pm_stale_after,
            "age_seconds": pm_age,
            "stale": pm_stale,
        },
        "strategy_loop": {
            "last_ok_at": _iso(row.strategy_loop_last_ok_at),
            "interval_seconds": sl_interval,
            "stale_after_seconds": sl_stale_after,
            "age_seconds": sl_age,
            "stale": sl_stale,
            "last_result": row.strategy_loop_last_result,
        },
        "unavailable_reasons": deduped,
        "grace_started_at": _iso(row.grace_started_at),
        "_row": row,
        "_pm_stale_after": pm_stale_after,
        "_sl_stale_after": sl_stale_after,
    }


def check_and_alert(session: Session, *, trading_mode: str | None = None, checked_at: datetime | None = None) -> dict:
    snapshot = evaluate_heartbeat(session, trading_mode=trading_mode, checked_at=checked_at)
    row: EngineHeartbeat = snapshot.pop("_row")
    pm_stale_after = snapshot.pop("_pm_stale_after")
    sl_stale_after = snapshot.pop("_sl_stale_after")
    status = snapshot["engine_status"]
    prev = row.last_engine_status

    if status == "unavailable" and not row.unavailable_alert_open:
        stale_loops = []
        if snapshot["position_monitor"]["stale"]:
            stale_loops.append("position_monitor")
        if snapshot["strategy_loop"]["stale"]:
            stale_loops.append("strategy_loop")
        payload = {
            "trading_mode": snapshot["trading_mode"],
            "stale_loops": stale_loops,
            "position_monitor_last_ok_at": snapshot["position_monitor"]["last_ok_at"],
            "strategy_loop_last_ok_at": snapshot["strategy_loop"]["last_ok_at"],
            "grace_started_at": snapshot["grace_started_at"],
            "position_monitor_stale_after_seconds": pm_stale_after,
            "strategy_loop_stale_after_seconds": sl_stale_after,
            "unavailable_reasons": snapshot["unavailable_reasons"],
        }
        session.add(RiskEvent(
            account_id=1, trading_mode=snapshot["trading_mode"],
            event_type=ALERT_UNAVAILABLE, symbol=None,
            triggered_at=checked_at or _now(),
            description=json.dumps(payload, ensure_ascii=False),
            resolved=False,
        ))
        row.unavailable_alert_open = True
    elif status == "available" and row.unavailable_alert_open:
        session.add(RiskEvent(
            account_id=1, trading_mode=snapshot["trading_mode"],
            event_type=ALERT_RECOVERED, symbol=None,
            triggered_at=checked_at or _now(),
            description=json.dumps({
                "trading_mode": snapshot["trading_mode"],
                "grace_started_at": snapshot["grace_started_at"],
                "engine_status": status,
            }, ensure_ascii=False),
            resolved=True, resolved_at=checked_at or _now(),
        ))
        row.unavailable_alert_open = False

    row.last_engine_status = status
    session.flush()
    _ = prev
    return snapshot


def persist_job_heartbeat(*, loop: str, trading_mode: str, last_result: str | None = None) -> None:
    from src.db.engines import get_session_factory

    db = get_session_factory()()
    try:
        if loop == "position_monitor":
            mark_position_monitor_ok(db, trading_mode=trading_mode)
        else:
            mark_strategy_loop_ok(db, trading_mode=trading_mode, last_result=last_result or "ran")
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("persist heartbeat failed loop=%s mode=%s", loop, trading_mode)
    finally:
        db.close()
