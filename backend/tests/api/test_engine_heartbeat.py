"""G-12 调度器心跳契约测试。"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.app import app
from src.db.session import get_db
from src.models import Base
from src.models.engine_heartbeat import EngineHeartbeat
from src.models.risk_event import RiskEvent
from src.models.user import User
from src.services.auth import create_access_token, hash_password
from src.services.system.engine_heartbeat import (
    check_and_alert,
    ensure_grace,
    evaluate_heartbeat,
    mark_position_monitor_ok,
    mark_strategy_loop_ok,
)


def _engine():
    eng = create_engine(os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:"))
    Base.metadata.create_all(eng)
    return eng


def _client(engine):
    def _override():
        s = Session(engine)
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override
    return TestClient(app)


def _seed_user(engine, *, role: str) -> str:
    with Session(engine) as s:
        s.add(User(
            id=1, username=role, email=f"{role}@t",
            password_hash=hash_password("test-password-12345"),
            role=role, status="active",
        ))
        s.commit()
    from src.configs.app_configs import get_app_config
    return create_access_token(
        subject="1", role=role, secret_key=get_app_config().APP_AUTH_SECRET_KEY,
    )


def test_trader_can_read_heartbeat():
    engine = _engine()
    token = _seed_user(engine, role="trader")
    cli = _client(engine)
    try:
        r = cli.get("/api/engine/heartbeat", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        data = body["data"]
        assert "grace_started_at" in data
        assert data["grace_started_at"]
        assert data["trading_mode"] in {"testnet", "mainnet"}
        assert data["engine_status"] in {"available", "unavailable", "starting"}
        assert "position_monitor" in data and "strategy_loop" in data
    finally:
        app.dependency_overrides.clear()


def test_heartbeat_unauthenticated_returns_401():
    cli = TestClient(app)
    r = cli.get("/api/engine/heartbeat")
    assert r.status_code == 401


def test_health_meaning_unchanged():
    cli = TestClient(app)
    r = cli.get("/api/health")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["status"] == "ok"
    assert "trading_mode" in data
    assert "engine_status" not in data
    assert "grace_started_at" not in data


def test_heartbeat_in_openapi():
    schema = app.openapi()
    assert "/api/engine/heartbeat" in schema["paths"]
    props = schema["components"]["schemas"]["EngineHeartbeatRead"]["properties"]
    assert "grace_started_at" in props


def test_starting_within_grace_and_unavailable_after_grace():
    engine = _engine()
    now = datetime.now(timezone.utc)
    with Session(engine) as s:
        row = ensure_grace(s, trading_mode="testnet", started_at=now)
        s.commit()
        snap = evaluate_heartbeat(s, trading_mode="testnet", checked_at=now + timedelta(seconds=5))
        assert snap["engine_status"] == "starting"
        assert snap["unavailable_reasons"] == []

        row.grace_started_at = now - timedelta(seconds=40)
        s.commit()
        snap2 = evaluate_heartbeat(s, trading_mode="testnet", checked_at=now)
        assert snap2["engine_status"] == "unavailable"
        assert "no_heartbeat" in snap2["unavailable_reasons"]


def test_trading_mode_isolation():
    engine = _engine()
    now = datetime.now(timezone.utc)
    with Session(engine) as s:
        ensure_grace(s, trading_mode="testnet", started_at=now - timedelta(hours=2))
        ensure_grace(s, trading_mode="mainnet", started_at=now)
        mark_position_monitor_ok(s, trading_mode="testnet", at=now)
        mark_strategy_loop_ok(s, trading_mode="testnet", last_result="ran", at=now)
        s.commit()
        testnet = evaluate_heartbeat(s, trading_mode="testnet", checked_at=now)
        mainnet = evaluate_heartbeat(s, trading_mode="mainnet", checked_at=now)
        assert testnet["engine_status"] == "available"
        assert mainnet["engine_status"] == "starting"
        assert mainnet["position_monitor"]["last_ok_at"] is None


def test_paused_skip_is_not_stale():
    engine = _engine()
    now = datetime.now(timezone.utc)
    with Session(engine) as s:
        ensure_grace(s, trading_mode="testnet", started_at=now - timedelta(hours=2))
        mark_position_monitor_ok(s, trading_mode="testnet", at=now)
        mark_strategy_loop_ok(s, trading_mode="testnet", last_result="skipped_paused", at=now)
        s.commit()
        snap = evaluate_heartbeat(s, trading_mode="testnet", checked_at=now)
        assert snap["engine_status"] == "available"
        assert snap["strategy_loop"]["last_result"] == "skipped_paused"
        assert snap["strategy_loop"]["stale"] is False


def test_periodic_check_writes_alert_without_heartbeat_api():
    engine = _engine()
    now = datetime.now(timezone.utc)
    with Session(engine) as s:
        row = ensure_grace(s, trading_mode="testnet", started_at=now - timedelta(hours=2))
        s.commit()
        check_and_alert(s, trading_mode="testnet", checked_at=now)
        s.commit()
        events = s.execute(
            select(RiskEvent).where(RiskEvent.event_type == "ENGINE_HEARTBEAT_UNAVAILABLE")
        ).scalars().all()
        assert len(events) == 1
        assert "grace_started_at" in events[0].description
        check_and_alert(s, trading_mode="testnet", checked_at=now + timedelta(seconds=5))
        s.commit()
        events2 = s.execute(
            select(RiskEvent).where(RiskEvent.event_type == "ENGINE_HEARTBEAT_UNAVAILABLE")
        ).scalars().all()
        assert len(events2) == 1
        mark_position_monitor_ok(s, trading_mode="testnet", at=now + timedelta(seconds=6))
        mark_strategy_loop_ok(s, trading_mode="testnet", last_result="ran", at=now + timedelta(seconds=6))
        check_and_alert(s, trading_mode="testnet", checked_at=now + timedelta(seconds=6))
        s.commit()
        recovered = s.execute(
            select(RiskEvent).where(RiskEvent.event_type == "ENGINE_HEARTBEAT_RECOVERED")
        ).scalars().all()
        assert len(recovered) == 1
        refreshed = s.execute(select(EngineHeartbeat).where(EngineHeartbeat.trading_mode == "testnet")).scalars().first()
        assert refreshed.unavailable_alert_open is False
        _ = row
