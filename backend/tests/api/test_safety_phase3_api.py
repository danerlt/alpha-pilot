"""Issue #30 API 权限、隔离与防绕过。"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.app import app
from src.controllers.dependencies import get_current_user
from src.db.session import get_db
from src.models import Base, RiskEvent
from src.models.reconciliation import ReconciliationRun


@pytest.fixture
def engine():
    eng = create_engine(os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:"))
    Base.metadata.create_all(eng)
    return eng


def _client(engine, role="admin"):
    def _override():
        s = Session(engine)
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1, username="u", role=role, status="active")
    return TestClient(app)


def test_viewer_cannot_self_check(engine):
    cli = _client(engine, role="viewer")
    r = cli.post("/api/onboarding/self-check", json={})
    assert r.json()["code"] == "400004"
    app.dependency_overrides.clear()


def test_risk_events_resolve_blocks_special_types(engine):
    s = Session(engine)
    e1 = RiskEvent(account_id=1, trading_mode="testnet", event_type="RECONCILIATION_CRITICAL", triggered_at=datetime.now(timezone.utc), description="c", resolved=False)
    e2 = RiskEvent(account_id=1, trading_mode="testnet", event_type="UNREALIZED_PNL_CIRCUIT_BREAKER", triggered_at=datetime.now(timezone.utc), description="u", resolved=False)
    s.add_all([e1, e2])
    s.commit()
    cli = _client(engine, role="admin")
    r1 = cli.post(f"/api/risk-events/{e1.id}/resolve", json={"reason": "nope"})
    r2 = cli.post(f"/api/risk-events/{e2.id}/resolve", json={"reason": "nope"})
    assert r1.json()["code"] == "600021"
    assert r2.json()["code"] == "600022"
    app.dependency_overrides.clear()
    s.close()


def test_resolve_breaker_cross_mode_404(engine):
    s = Session(engine)
    e = RiskEvent(account_id=1, trading_mode="mainnet", event_type="CIRCUIT_BREAKER_TRIGGERED", triggered_at=datetime.now(timezone.utc), description="x", resolved=False)
    s.add(e)
    s.commit()
    cli = _client(engine, role="admin")
    r = cli.post(f"/api/commands/resolve-breaker/{e.id}", json={"reason": "x"})
    assert r.json()["code"] == "400005"
    app.dependency_overrides.clear()
    s.close()


def test_sync_stop_loss_cross_mode(engine):
    from src.models.position import Position

    s = Session(engine)
    p = Position(account_id=1, trading_mode="mainnet", symbol="BTCUSDT", status="open", side="LONG", quantity=0.01, entry_price=1, stop_loss=0.9, opened_at=datetime.now(timezone.utc))
    s.add(p)
    s.commit()
    cli = _client(engine, role="trader")
    r = cli.post(f"/api/positions/{p.id}/sync-stop-loss")
    assert r.json()["code"] == "400005"
    app.dependency_overrides.clear()
    s.close()


def test_reconciliation_list_filters_mode(engine):
    s = Session(engine)
    s.add(ReconciliationRun(account_id=1, trading_mode="mainnet", trigger_source="manual", status="completed", severity="NONE", started_at=datetime.now(timezone.utc), resolved=True))
    s.add(ReconciliationRun(account_id=1, trading_mode="testnet", trigger_source="manual", status="completed", severity="NONE", started_at=datetime.now(timezone.utc), resolved=True))
    s.commit()
    cli = _client(engine, role="viewer")
    r = cli.get("/api/reconciliation/runs?limit=20")
    data = r.json()["data"]
    assert all(row["trading_mode"] == "testnet" for row in data)
    app.dependency_overrides.clear()
    s.close()


def test_manual_override_cannot_skip_new_gates(engine):
    from src.services.execution.manual_trade import NON_OVERRIDABLE

    for key in ("reconciliation_status", "market_data_freshness", "unrealized_pnl_breaker", "unprotected_positions"):
        assert key in NON_OVERRIDABLE
